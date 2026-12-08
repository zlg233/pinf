"""个性化早产儿护理计划 API 路由。"""

from datetime import date, datetime
from flask import Blueprint, jsonify, request

from models import db
from models.baby import Baby
from models.care_plan import BabyCareProfile, CarePlan, CareTaskLog
from utils.auth import token_required
from utils.care_plan_engine import calculate_age_metrics, load_preterm_templates
from utils.care_plan_service import (
    build_task_progress,
    generate_and_save_baby_care_plan,
    resolve_period_keys,
)

care_plan_bp = Blueprint("care_plan", __name__)

VALID_FEEDING_MODES = {"breast_milk", "fortified_breast_milk", "mixed", "formula", ""}
VALID_FORTIFICATIONS = {"hmf_full", "hmf_half", "pdf", "none", ""}
VALID_RISK_LEVELS = {"high", "medium", "low", ""}


def _parse_optional_date(raw):
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        return date.fromisoformat(raw.strip()[:10])
    raise ValueError("日期格式应为 YYYY-MM-DD")


def _get_owned_baby(user_id: int, baby_id: int) -> Baby | None:
    return Baby.query.filter_by(id=baby_id, user_id=user_id).first()


@care_plan_bp.route("/care-plans/templates", methods=["GET"])
@token_required
def get_care_plan_templates(current_user):
    return jsonify({"status": "success", "data": load_preterm_templates()})


@care_plan_bp.route("/babies/<int:baby_id>/care-profile", methods=["GET"])
@token_required
def get_baby_care_profile(current_user, baby_id):
    baby = _get_owned_baby(current_user.id, baby_id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    profile = BabyCareProfile.query.filter_by(baby_id=baby.id).first()
    return jsonify(
        {
            "status": "success",
            "data": {
                "hasProfile": profile is not None,
                "profile": profile.to_dict() if profile else None,
                "age": calculate_age_metrics(baby.to_dict()),
            },
        }
    )


@care_plan_bp.route("/babies/<int:baby_id>/care-profile", methods=["PUT"])
@token_required
def upsert_baby_care_profile(current_user, baby_id):
    baby = _get_owned_baby(current_user.id, baby_id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "请求体须为 JSON 对象"}), 400

    feeding_mode = (data.get("feedingMode") or "").strip()
    fortification = (data.get("fortificationPlan") or "").strip()
    risk_level = (data.get("nutritionRiskLevel") or "").strip().lower()
    if feeding_mode not in VALID_FEEDING_MODES:
        return jsonify({"status": "error", "message": "无效的喂养方式"}), 400
    if fortification not in VALID_FORTIFICATIONS:
        return jsonify({"status": "error", "message": "无效的强化方案"}), 400
    if risk_level not in VALID_RISK_LEVELS:
        return jsonify({"status": "error", "message": "无效的营养风险等级"}), 400

    try:
        discharge_date = _parse_optional_date(data.get("dischargeDate"))
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    profile = BabyCareProfile.query.filter_by(baby_id=baby.id).first()
    if profile is None:
        profile = BabyCareProfile(baby_id=baby.id)
        db.session.add(profile)

    if "birthWeightG" in data:
        profile.birth_weight_g = int(data["birthWeightG"]) if data["birthWeightG"] not in (None, "") else None
    if "birthLengthCm" in data:
        profile.birth_length_cm = float(data["birthLengthCm"]) if data["birthLengthCm"] not in (None, "") else None
    if "birthHeadCm" in data:
        profile.birth_head_cm = float(data["birthHeadCm"]) if data["birthHeadCm"] not in (None, "") else None
    if "dischargeDate" in data:
        profile.discharge_date = discharge_date
    if "dischargeWeightG" in data:
        profile.discharge_weight_g = int(data["dischargeWeightG"]) if data["dischargeWeightG"] not in (None, "") else None
    if "nutritionRiskLevel" in data:
        profile.nutrition_risk_level = risk_level or None
    if "feedingMode" in data:
        profile.feeding_mode = feeding_mode or None
    if "fortificationPlan" in data:
        profile.fortification_plan = fortification or None
    if "complications" in data and isinstance(data["complications"], list):
        profile.complications = [str(item) for item in data["complications"] if str(item).strip()]
    if "capabilities" in data and isinstance(data["capabilities"], dict):
        profile.capabilities = {str(k): bool(v) for k, v in data["capabilities"].items() if v is not None}
    if "consecutiveNormalAssessments" in data and data["consecutiveNormalAssessments"] is not None:
        profile.consecutive_normal_assessments = max(0, int(data["consecutiveNormalAssessments"]))
    if "note" in data:
        profile.note = (data.get("note") or "").strip() or None

    db.session.commit()
    return jsonify(
        {
            "status": "success",
            "message": "护理档案已保存",
            "data": {
                "hasProfile": True,
                "profile": profile.to_dict(),
                "age": calculate_age_metrics(baby.to_dict()),
            },
        }
    )


@care_plan_bp.route("/babies/<int:baby_id>/care-plans/generate", methods=["POST"])
@token_required
def generate_baby_care_plan(current_user, baby_id):
    from flask import current_app
    from utils.rate_limit import check_rate_limit

    cfg = current_app.config
    allowed, retry_after = check_rate_limit(
        "care_plan_generate",
        str(current_user.id),
        int(cfg.get("RATE_LIMIT_AI_MAX_ATTEMPTS", 20)),
        int(cfg.get("RATE_LIMIT_AI_WINDOW_SECONDS", 300)),
    )
    if not allowed:
        return jsonify({"status": "error", "message": f"生成计划过于频繁，请 {retry_after} 秒后再试"}), 429

    baby = _get_owned_baby(current_user.id, baby_id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "请求体须为 JSON 对象"}), 400

    checkin = data.get("checkin") if isinstance(data.get("checkin"), dict) else {}
    try:
        ref_date = _parse_optional_date(data.get("referenceDate"))
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    plan = generate_and_save_baby_care_plan(
        user_id=current_user.id,
        baby=baby,
        checkin=checkin,
        reference_date=ref_date,
    )
    return (
        jsonify(
            {
                "status": "success",
                "message": "个性化护理计划已生成",
                "data": {
                    "plan": plan.to_dict(),
                    "taskProgress": build_task_progress(plan, ref_date=ref_date),
                },
            }
        ),
        201,
    )


@care_plan_bp.route("/babies/<int:baby_id>/care-plans/current", methods=["GET"])
@token_required
def get_current_baby_care_plan(current_user, baby_id):
    baby = _get_owned_baby(current_user.id, baby_id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    try:
        ref_date = _parse_optional_date(request.args.get("date"))
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    profile = BabyCareProfile.query.filter_by(baby_id=baby.id).first()
    plan = (
        CarePlan.query.filter_by(
            user_id=current_user.id,
            subject_type="baby",
            subject_id=baby.id,
            is_active=True,
        )
        .order_by(CarePlan.created_at.desc(), CarePlan.id.desc())
        .first()
    )

    if plan is None and request.args.get("auto") in ("1", "true"):
        plan = generate_and_save_baby_care_plan(
            user_id=current_user.id,
            baby=baby,
            checkin={},
            reference_date=ref_date,
        )

    is_review_overdue = bool(plan and plan.review_due_at and datetime.utcnow() >= plan.review_due_at)
    return jsonify(
        {
            "status": "success",
            "data": {
                "hasProfile": profile is not None,
                "profile": profile.to_dict() if profile else None,
                "age": calculate_age_metrics(baby.to_dict(), reference_date=ref_date),
                "plan": plan.to_dict() if plan else None,
                "isReviewOverdue": is_review_overdue,
                "taskProgress": build_task_progress(plan, ref_date=ref_date) if plan else None,
            },
        }
    )


@care_plan_bp.route("/babies/<int:baby_id>/care-plans/history", methods=["GET"])
@token_required
def list_baby_care_plan_history(current_user, baby_id):
    baby = _get_owned_baby(current_user.id, baby_id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(50, max(1, request.args.get("per_page", 10, type=int)))

    pager = (
        CarePlan.query.filter_by(
            user_id=current_user.id,
            subject_type="baby",
            subject_id=baby.id,
        )
        .order_by(CarePlan.created_at.desc(), CarePlan.id.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    return jsonify(
        {
            "status": "success",
            "data": [item.to_dict() for item in pager.items],
            "pagination": {
                "page": page,
                "perPage": per_page,
                "total": pager.total,
                "pages": pager.pages,
                "hasNext": pager.has_next,
                "hasPrev": pager.has_prev,
            },
        }
    )


@care_plan_bp.route("/care-plans/<int:plan_id>/tasks/toggle", methods=["POST"])
@token_required
def toggle_care_plan_task(current_user, plan_id):
    plan = CarePlan.query.filter_by(id=plan_id, user_id=current_user.id).first()
    if not plan:
        return jsonify({"status": "error", "message": "护理计划不存在或无权限"}), 404

    data = request.get_json(silent=True) or {}
    task_code = (data.get("taskCode") or "").strip()
    if not task_code:
        return jsonify({"status": "error", "message": "缺少 taskCode"}), 400

    try:
        ref_date = _parse_optional_date(data.get("date"))
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    content = plan.plan_content or {}
    daily_codes = {t["id"] for t in (content.get("dailyTasks") or []) if isinstance(t, dict) and t.get("id")}
    weekly_codes = {t["id"] for t in (content.get("weeklyTasks") or []) if isinstance(t, dict) and t.get("id")}

    daily_key, weekly_key = resolve_period_keys(ref_date)
    if task_code in daily_codes:
        period_key = daily_key
    elif task_code in weekly_codes:
        period_key = weekly_key
    else:
        return jsonify({"status": "error", "message": "该任务不属于当前护理计划"}), 400

    completed = bool(data.get("completed", True))
    record_value = (str(data["recordValue"]).strip()[:500] if data.get("recordValue") not in (None, "") else None)

    log = CareTaskLog.query.filter_by(
        plan_id=plan.id,
        task_code=task_code,
        period_key=period_key,
    ).first()
    if log is None:
        log = CareTaskLog(
            plan_id=plan.id,
            user_id=current_user.id,
            task_code=task_code,
            period_key=period_key,
        )
        db.session.add(log)

    log.completed = completed
    if "recordValue" in data:
        log.record_value = record_value
    log.completed_at = datetime.utcnow()
    db.session.commit()

    return jsonify(
        {
            "status": "success",
            "message": "打卡状态已更新",
            "data": {
                "log": log.to_dict(),
                "taskProgress": build_task_progress(plan, ref_date=ref_date),
            },
        }
    )
