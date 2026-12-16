"""生长预警微信订阅消息分发层。

将 `services.growth.notify` 生成的推送载荷接入：
1. 写入成长/喂养/发育记录后的即时触发（红灯即时、橙灯入队当日发送、黄灯仅记录待周报汇总）；
2. `NotificationSubscription` 同日同等级去重与升级补推（`should_push`）；
3. 到期订阅由 `notification_scheduler.process_due_subscriptions` 扫描发送。

未配置 `WECHAT_MP_TEMPLATE_GROWTH` 或用户未绑定 `wx_openid` 时安全跳过并记日志，不阻塞主链路。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging

from flask import current_app

from models import db
from models.baby import Baby
from models.development_assessment import DevelopmentAssessment
from models.feeding_log import FeedingLog
from models.growth import GrowthRecord
from models.notification_subscription import NotificationSubscription
from models.user import User

from . import notify
from .service import evaluate_baby

log = logging.getLogger(__name__)

GROWTH_CHANNEL = "wechat_mp_growth"
_LEVEL_RANK = {"green": 0, "yellow": 1, "orange": 2, "red": 3}


def _load_records_and_context(baby_id: int) -> tuple[list[dict], list[dict], list[dict]]:
    records = (
        GrowthRecord.query.filter_by(baby_id=baby_id)
        .order_by(GrowthRecord.recorded_at.asc())
        .all()
    )
    since = date.today() - timedelta(days=30)
    logs = (
        FeedingLog.query.filter_by(baby_id=baby_id)
        .filter(FeedingLog.record_date >= since)
        .order_by(FeedingLog.record_date.asc())
        .all()
    )
    devs = (
        DevelopmentAssessment.query.filter_by(baby_id=baby_id)
        .order_by(DevelopmentAssessment.assessed_at.desc())
        .limit(10)
        .all()
    )
    return (
        [
            {
                "id": r.id,
                "metric": r.metric,
                "value": r.value,
                "unit": r.unit,
                "recordedAt": r.recorded_at.isoformat(),
                "note": r.note,
            }
            for r in records
        ],
        [x.to_dict() for x in logs],
        [x.to_dict() for x in devs],
    )


def _evaluate_for_baby(baby: Baby, *, now: datetime | None = None) -> dict:
    records, logs, devs = _load_records_and_context(baby.id)
    return evaluate_baby(
        birthday=baby.birthday,
        gender=baby.gender or "男",
        gestational_weeks=baby.gestational_weeks,
        due_date=baby.due_date,
        records=records,
        feeding_logs=logs,
        development_assessments=devs,
        with_narrative=False,
        now=now,
    )


def _highest_sent_level_today(baby_id: int, day_str: str) -> tuple[str | None, set[str]]:
    subs = NotificationSubscription.query.filter_by(
        baby_id=baby_id,
        channel=GROWTH_CHANNEL,
    ).all()
    tokens: set[str] = set()
    highest: str | None = None
    best_rank = 0
    suffix = f":{day_str}"
    for sub in subs:
        tok = (sub.token or "").strip()
        if not tok.endswith(suffix):
            continue
        tokens.add(tok)
        parts = tok.split(":")
        if len(parts) >= 4:
            lvl = parts[2].lower()
            rank = _LEVEL_RANK.get(lvl, 0)
            if rank > best_rank:
                best_rank = rank
                highest = lvl
    return highest, tokens


def dispatch_growth_alert(baby: Baby, user: User | None = None, *, now: datetime | None = None) -> dict:
    """在数据写入后评估预警等级并执行去重推送或入队。全程异常兜底不抛出。"""
    now = now or datetime.utcnow()
    try:
        result = _evaluate_for_baby(baby, now=now)
        payload = notify.build_alert_notification(
            baby_id=baby.id,
            baby_name=baby.name or "宝宝",
            alert=result.get("alert") or {},
            risk=result.get("risk"),
            now=now,
        )
        if payload is None:
            return {"dispatched": False, "reason": "green"}

        day_str = now.strftime("%Y-%m-%d")
        previous_level, existing_tokens = _highest_sent_level_today(baby.id, day_str)
        if payload.dedupe_key in existing_tokens or not notify.should_push(previous_level, payload.priority):
            return {"dispatched": False, "reason": "deduped", "payload": payload.to_dict()}

        template_id = (current_app.config.get("WECHAT_MP_TEMPLATE_GROWTH") or "").strip()
        if not template_id:
            log.info("未配置 WECHAT_MP_TEMPLATE_GROWTH，跳过生长预警订阅推送: baby_id=%s level=%s", baby.id, payload.priority)
            return {"dispatched": False, "reason": "template_not_configured", "payload": payload.to_dict()}

        target_user = user or db.session.get(User, baby.user_id)
        openid = (getattr(target_user, "wx_openid", None) or "").strip() if target_user else ""
        if not openid:
            log.info("用户未绑定 wx_openid，跳过生长预警订阅推送: baby_id=%s", baby.id)
            return {"dispatched": False, "reason": "missing_openid", "payload": payload.to_dict()}

        if payload.channel == "immediate":
            from utils.wechat_mp_subscribe import send_subscribe_message

            mp_data = {k: {"value": v} for k, v in payload.data.items()}
            resp = send_subscribe_message(
                openid,
                template_id,
                f"pages/growth/index?babyId={baby.id}",
                mp_data,
            )
            if isinstance(resp, dict) and resp.get("errcode", 0) != 0:
                log.warning("生长预警微信订阅消息返回异常: baby_id=%s resp=%s", baby.id, resp)
                return {"dispatched": False, "reason": "wechat_error", "payload": payload.to_dict()}

            db.session.add(
                NotificationSubscription(
                    user_id=target_user.id,
                    baby_id=baby.id,
                    channel=GROWTH_CHANNEL,
                    token=payload.dedupe_key,
                    remind_time=now,
                    status="sent",
                    sent_at=now,
                )
            )
            db.session.commit()
            return {"dispatched": True, "mode": "immediate", "payload": payload.to_dict()}

        if payload.channel == "same_day":
            remind_at = (
                datetime.fromisoformat(payload.scheduled_at)
                if payload.scheduled_at
                else now + timedelta(minutes=60)
            )
            db.session.add(
                NotificationSubscription(
                    user_id=target_user.id,
                    baby_id=baby.id,
                    channel=GROWTH_CHANNEL,
                    token=payload.dedupe_key,
                    remind_time=remind_at,
                    status="pending",
                )
            )
            db.session.commit()
            return {"dispatched": True, "mode": "queued", "payload": payload.to_dict()}

        log.info("黄色生长预警暂不即时推送（进周报汇总）: baby_id=%s", baby.id)
        return {"dispatched": False, "reason": "weekly_digest_deferred", "payload": payload.to_dict()}
    except Exception:
        db.session.rollback()
        log.exception("dispatch_growth_alert failed: baby_id=%s", getattr(baby, "id", None))
        return {"dispatched": False, "reason": "error"}


def send_due_growth_subscription(sub: NotificationSubscription, template_id: str) -> str:
    """由通知调度器调用，发送已到期的生长预警订阅。返回 'sent' | 'missed' | 'retry'。"""
    target_user = db.session.get(User, sub.user_id)
    baby = db.session.get(Baby, sub.baby_id) if sub.baby_id else None
    openid = (getattr(target_user, "wx_openid", None) or "").strip() if target_user else ""
    if not template_id or not target_user or not baby or not openid:
        return "missed"

    now = datetime.utcnow()
    result = _evaluate_for_baby(baby, now=now)
    payload = notify.build_alert_notification(
        baby_id=baby.id,
        baby_name=baby.name or "宝宝",
        alert=result.get("alert") or {},
        risk=result.get("risk"),
        now=now,
    )
    if payload is None:
        return "missed"

    from utils.wechat_mp_subscribe import send_subscribe_message

    mp_data = {k: {"value": v} for k, v in payload.data.items()}
    resp = send_subscribe_message(
        openid,
        template_id,
        f"pages/growth/index?babyId={baby.id}",
        mp_data,
    )
    if isinstance(resp, dict) and resp.get("errcode", 0) != 0:
        log.warning("到期生长预警推送失败: sub_id=%s resp=%s", sub.id, resp)
        return "retry"
    return "sent"
