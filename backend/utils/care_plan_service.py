"""护理计划业务编排服务与跨模块宝宝健康摘要接口。

包含：
1. 生成并持久化新版本护理计划快照（自动归档历史版本）
2. 计算每日（YYYY-MM-DD）与自然周（YYYY-Www）打卡进度
3. `get_baby_health_summary`：供任务 ①「RAG 智能问答」直接读取宝宝矫正月龄、体重趋势、喂养档案与既往风险
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from models import db
from models.appointment import Appointment
from models.baby import Baby
from models.care_plan import BabyCareProfile, CarePlan, CareTaskLog
from models.feeding_log import FeedingLog
from models.growth import GrowthRecord
from services.growth.care_bridge import to_care_plan_checkin
from utils.care_plan_ai import customize_weekly_focus_via_n8n
from utils.care_plan_engine import calculate_age_metrics, evaluate_preterm_care_plan


def resolve_period_keys(ref_date: date | None = None) -> tuple[str, str]:
    d = ref_date or date.today()
    iso_year, iso_week, _ = d.isocalendar()
    return d.isoformat(), f"{iso_year}-W{iso_week:02d}"


def build_task_progress(plan: CarePlan, ref_date: date | None = None) -> dict[str, Any]:
    daily_key, weekly_key = resolve_period_keys(ref_date)
    content = plan.plan_content or {}
    daily_tasks = content.get("dailyTasks") or []
    weekly_tasks = content.get("weeklyTasks") or []
    daily_codes = {t["id"] for t in daily_tasks if isinstance(t, dict) and t.get("id")}
    weekly_codes = {t["id"] for t in weekly_tasks if isinstance(t, dict) and t.get("id")}

    logs = (
        CareTaskLog.query.filter_by(plan_id=plan.id)
        .filter(CareTaskLog.period_key.in_([daily_key, weekly_key]))
        .all()
    )

    log_map: dict[str, dict[str, Any]] = {}
    daily_done = 0
    weekly_done = 0

    for log in logs:
        if log.task_code in daily_codes and log.period_key == daily_key:
            log_map[log.task_code] = log.to_dict()
            if log.completed:
                daily_done += 1
        elif log.task_code in weekly_codes and log.period_key == weekly_key:
            log_map[log.task_code] = log.to_dict()
            if log.completed:
                weekly_done += 1

    return {
        "dailyPeriodKey": daily_key,
        "weeklyPeriodKey": weekly_key,
        "dailyCompletedCount": daily_done,
        "dailyTotalCount": len(daily_codes),
        "weeklyCompletedCount": weekly_done,
        "weeklyTotalCount": len(weekly_codes),
        "taskLogs": log_map,
    }


def _find_upcoming_appointment(baby_id: int) -> dict[str, Any] | None:
    now = datetime.utcnow()
    appt = (
        Appointment.query.filter_by(baby_id=baby_id)
        .filter(Appointment.status == "pending", Appointment.scheduled_at >= now - timedelta(days=1))
        .order_by(Appointment.scheduled_at.asc())
        .first()
    )
    return appt.to_dict() if appt else None


def _derive_feeding_checkin(baby_id: int, reference_date: date | None = None) -> dict[str, Any]:
    """从喂养日记自动折算照护计划所需的 checkin 字段，缺省安全返回空字典。"""
    try:
        anchor = reference_date or date.today()
        since = anchor - timedelta(days=14)
        logs = (
            FeedingLog.query.filter_by(baby_id=baby_id)
            .filter(FeedingLog.record_date >= since, FeedingLog.record_date <= anchor)
            .order_by(FeedingLog.record_date.asc())
            .all()
        )
        return to_care_plan_checkin([x.to_dict() for x in logs], reference_date=reference_date)
    except Exception:
        db.session.rollback()
        return {}


def generate_and_save_baby_care_plan(
    user_id: int,
    baby: Baby,
    checkin: dict[str, Any] | None = None,
    reference_date: date | None = None,
) -> CarePlan:
    profile_row = BabyCareProfile.query.filter_by(baby_id=baby.id).first()
    profile_dict = profile_row.to_dict() if profile_row else {}
    growth_rows = (
        GrowthRecord.query.filter_by(baby_id=baby.id)
        .order_by(GrowthRecord.recorded_at.asc(), GrowthRecord.id.asc())
        .all()
    )
    growth_dicts = [g.to_dict() for g in growth_rows]
    upcoming_appt = _find_upcoming_appointment(baby.id)
    baby_dict = baby.to_dict()
    derived_chk = _derive_feeding_checkin(baby.id, reference_date)
    chk = {**derived_chk, **(checkin or {})}

    evaluation = evaluate_preterm_care_plan(
        baby=baby_dict,
        profile=profile_dict,
        growth_records=growth_dicts,
        checkin=chk,
        upcoming_appointment=upcoming_appt,
        reference_date=reference_date,
    )

    weekly_focus, ai_used = customize_weekly_focus_via_n8n(
        evaluation=evaluation,
        baby=baby_dict,
        profile=profile_dict,
        checkin=chk,
    )
    evaluation["weeklyFocus"] = weekly_focus
    evaluation["aiGenerated"] = ai_used

    # 归档当前宝宝旧激活计划，保存新版本快照（满足 8.6-04 可追溯性）
    CarePlan.query.filter_by(
        user_id=user_id,
        subject_type="baby",
        subject_id=baby.id,
        is_active=True,
    ).update({"is_active": False}, synchronize_session=False)

    now_utc = datetime.utcnow()
    due_hours = evaluation.get("reviewDueHours")
    review_due_at = (now_utc + timedelta(hours=int(due_hours))) if due_hours else None

    plan = CarePlan(
        user_id=user_id,
        subject_type="baby",
        subject_id=baby.id,
        stage_code=evaluation["stageCode"],
        risk_level=evaluation["riskLevel"],
        nutrition_risk_category=evaluation["nutritionRiskCategory"],
        pause_routine_plan=evaluation["pauseRoutinePlan"],
        ai_generated=ai_used,
        input_snapshot={
            "baby": baby_dict,
            "profile": profile_dict,
            "checkin": chk,
            "latestMetrics": evaluation["metrics"],
            "age": evaluation["age"],
        },
        plan_content=evaluation,
        review_due_at=review_due_at,
        is_active=True,
        created_at=now_utc,
    )
    db.session.add(plan)
    db.session.commit()
    return plan


def get_baby_health_summary(baby_id: int, user_id: int | None = None) -> dict[str, Any] | None:
    """为 RAG 智能问答提供结构化+提示词友好的宝宝个体健康画像（零耦合只读接口）。"""
    query = Baby.query.filter_by(id=baby_id)
    if user_id is not None:
        query = query.filter_by(user_id=user_id)
    baby = query.first()
    if not baby:
        return None

    profile_row = BabyCareProfile.query.filter_by(baby_id=baby.id).first()
    profile_dict = profile_row.to_dict() if profile_row else {}
    growth_rows = (
        GrowthRecord.query.filter_by(baby_id=baby.id)
        .order_by(GrowthRecord.recorded_at.asc(), GrowthRecord.id.asc())
        .all()
    )
    active_plan = CarePlan.query.filter_by(
        subject_type="baby", subject_id=baby.id, is_active=True
    ).first()

    age = calculate_age_metrics(baby.to_dict())
    plan_checkin = ((active_plan.input_snapshot or {}).get("checkin") if active_plan else None) or {}
    merged_checkin = {**_derive_feeding_checkin(baby.id), **plan_checkin}
    eval_preview = evaluate_preterm_care_plan(
        baby=baby.to_dict(),
        profile=profile_dict,
        growth_records=[g.to_dict() for g in growth_rows],
        checkin=merged_checkin,
    )

    metrics = eval_preview["metrics"]
    signals = [s["title"] for s in eval_preview["triggeredSignals"]]
    lines = [
        f"宝宝姓名：{baby.name}（性别：{baby.gender or '未知'}）",
        f"出生胎龄：{age['birthGestationalWeeks'] or '未填'} 周；实际月龄：{age['actualText']}；矫正月龄：{age['correctedText']}",
        f"当前阶段：{eval_preview['stageCode']} {eval_preview['stageName']}（营养风险等级：{eval_preview['nutritionRiskCategory']}）",
        f"最近体重：{metrics['latestWeightKg'] or '未记录'} kg；周增重趋势：{metrics['weightGainGPerWeek'] if metrics['weightGainGPerWeek'] is not None else '记录不足'} g/周",
        f"喂养方式：{profile_dict.get('feedingMode') or '未建档'}；强化方案：{profile_dict.get('fortificationPlan') or '未建档'}",
        f"近期风险等级：{eval_preview['riskLevel']}；触发风险点：{'、'.join(signals) if signals else '无'}",
    ]

    return {
        "babyId": baby.id,
        "age": age,
        "stageCode": eval_preview["stageCode"],
        "nutritionRiskCategory": eval_preview["nutritionRiskCategory"],
        "riskLevel": eval_preview["riskLevel"],
        "metrics": metrics,
        "profile": profile_dict,
        "triggeredSignals": eval_preview["triggeredSignals"],
        "promptText": "\n".join(lines),
    }
