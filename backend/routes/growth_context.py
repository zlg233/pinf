"""喂养日记与发育评估的录入接口。

这两块数据原先没有落库，导致风险识别里「喂养」「发育」两个入参一直是空的。
上一版只能靠调用方手工传布尔值，等于把判断留给了护理端；现在护理端只要按天
记日记、按次录评估，聚合与判断由 `services/growth/feeding_context.py` 负责。

接口设计取「日记」语义：同一天重复提交即覆盖，不做多版本，避免家长改一次
就多一条脏数据。
"""

from __future__ import annotations

from datetime import date, datetime

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy.exc import IntegrityError

from models import db
from models.baby import Baby
from models.development_assessment import DevelopmentAssessment
from models.feeding_log import FeedingLog
from services.growth.alert_dispatch import dispatch_growth_alert
from utils.auth import token_required

growth_context_bp = Blueprint("growth_context", __name__)

FEED_TYPES = ("breast", "formula", "mixed")
MAX_LIST_DAYS = 120


def _check_baby(baby_id, user_id):
    return Baby.query.filter_by(id=baby_id, user_id=user_id).first()


def _parse_date(value, field_name="recordDate"):
    try:
        return datetime.fromisoformat(str(value)).date()
    except (ValueError, TypeError):
        raise ValueError(f"{field_name} 需为 YYYY-MM-DD")


def _parse_datetime(value, field_name="assessedAt"):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except (ValueError, TypeError):
        raise ValueError(f"{field_name} 需为 ISO8601 时间")


def _clamp(value, low, high, default=None):
    if value is None:
        return default
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, v))


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "是")
    return bool(value)


# ---------------------------------------------------------------------------
# 喂养日记
# ---------------------------------------------------------------------------

@growth_context_bp.route("/babies/<int:baby_id>/feeding", methods=["GET"])
@token_required
def list_feeding(current_user, baby_id):
    baby = _check_baby(baby_id, current_user.id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    try:
        days = min(int(request.args.get("days", 30)), MAX_LIST_DAYS)
    except (TypeError, ValueError):
        days = 30

    since = date.today().toordinal() - days + 1
    logs = (
        FeedingLog.query.filter_by(baby_id=baby.id)
        .filter(FeedingLog.record_date >= date.fromordinal(max(since, 1)))
        .order_by(FeedingLog.record_date.desc())
        .all()
    )
    return jsonify({"status": "success", "data": [log.to_dict() for log in logs]})


def _apply_feeding_payload(log: FeedingLog, data: dict, feed_type: str | None) -> None:
    log.feed_type = feed_type
    log.total_volume_ml = _clamp(data.get("totalVolumeMl", data.get("total_volume_ml")), 0, 3000)
    log.feed_count = _clamp(data.get("feedCount", data.get("feed_count")), 0, 40, None)
    log.breast_duration_min = _clamp(
        data.get("breastDurationMin", data.get("breast_duration_min")), 0, 1440, None
    )
    log.refusal = _as_bool(data.get("refusal", False))
    log.choking = _as_bool(data.get("choking", False))
    log.vomiting_count = int(_clamp(data.get("vomitingCount", data.get("vomiting_count")), 0, 30, 0))
    log.poor_feeding = _as_bool(data.get("poorFeeding", data.get("poor_feeding", False)))
    log.note = data.get("note")


@growth_context_bp.route("/babies/<int:baby_id>/feeding", methods=["POST"])
@token_required
def upsert_feeding(current_user, baby_id):
    baby = _check_baby(baby_id, current_user.id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "请求体须为 JSON 对象"}), 400
    try:
        record_date = _parse_date(data.get("recordDate") or data.get("record_date"))
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    feed_type = data.get("feedType") or data.get("feed_type")
    if feed_type is not None and feed_type not in FEED_TYPES:
        return jsonify({"status": "error",
                        "message": f"feedType 仅支持 {', '.join(FEED_TYPES)}"}), 400

    try:
        log = FeedingLog.query.filter_by(baby_id=baby.id, record_date=record_date).first()
        if log is None:
            log = FeedingLog(baby_id=baby.id, user_id=current_user.id, record_date=record_date)
            db.session.add(log)
        else:
            log.user_id = current_user.id

        _apply_feeding_payload(log, data, feed_type)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            log = FeedingLog.query.filter_by(baby_id=baby.id, record_date=record_date).first()
            if log is None:
                raise
            log.user_id = current_user.id
            _apply_feeding_payload(log, data, feed_type)
            db.session.commit()

        log_payload = log.to_dict()
        dispatch_growth_alert(baby, current_user)
        return jsonify({
            "status": "success",
            "message": "已保存",
            "data": log_payload,
        })
    except Exception:  # pragma: no cover
        current_app.logger.exception("upsert_feeding failed")
        db.session.rollback()
        return jsonify({"status": "error", "message": "保存失败，请稍后重试"}), 500


@growth_context_bp.route("/feeding/<int:log_id>", methods=["DELETE"])
@token_required
def delete_feeding(current_user, log_id):
    log = (
        FeedingLog.query.join(Baby, Baby.id == FeedingLog.baby_id)
        .filter(FeedingLog.id == log_id, Baby.user_id == current_user.id)
        .first()
    )
    if not log:
        return jsonify({"status": "error", "message": "记录不存在或无权限"}), 404
    try:
        db.session.delete(log)
        db.session.commit()
        return jsonify({"status": "success", "message": "已删除"})
    except Exception:  # pragma: no cover
        current_app.logger.exception("delete_feeding failed")
        db.session.rollback()
        return jsonify({"status": "error", "message": "删除失败，请稍后重试"}), 500


# ---------------------------------------------------------------------------
# 发育评估
# ---------------------------------------------------------------------------

@growth_context_bp.route("/babies/<int:baby_id>/development", methods=["GET"])
@token_required
def list_development(current_user, baby_id):
    baby = _check_baby(baby_id, current_user.id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    items = (
        DevelopmentAssessment.query.filter_by(baby_id=baby.id)
        .order_by(DevelopmentAssessment.assessed_at.desc())
        .limit(20)
        .all()
    )
    return jsonify({"status": "success", "data": [a.to_dict() for a in items]})


@growth_context_bp.route("/babies/<int:baby_id>/development", methods=["POST"])
@token_required
def create_development(current_user, baby_id):
    baby = _check_baby(baby_id, current_user.id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    data = request.get_json(silent=True) or {}
    raw_time = data.get("assessedAt") or data.get("assessed_at")
    try:
        assessed_at = _parse_datetime(raw_time) if raw_time else datetime.utcnow()
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    try:
        item = DevelopmentAssessment(
            baby_id=baby.id,
            user_id=current_user.id,
            assessed_at=assessed_at,
            corrected_age_months=_clamp(
                data.get("correctedAgeMonths", data.get("corrected_age_months")), 0, 72
            ),
            motor_delay=_as_bool(data.get("motorDelay", data.get("motor_delay", False))),
            fine_motor_delay=_as_bool(data.get("fineMotorDelay", data.get("fine_motor_delay", False))),
            language_delay=_as_bool(data.get("languageDelay", data.get("language_delay", False))),
            social_delay=_as_bool(data.get("socialDelay", data.get("social_delay", False))),
            abnormal_signs=_as_bool(data.get("abnormalSigns", data.get("abnormal_signs", False))),
            assessed_by=data.get("assessedBy") or data.get("assessed_by"),
            note=data.get("note"),
        )
        db.session.add(item)
        db.session.commit()
        item_payload = item.to_dict()
        dispatch_growth_alert(baby, current_user)
        return jsonify({"status": "success", "message": "已保存", "data": item_payload})
    except Exception:  # pragma: no cover
        current_app.logger.exception("create_development failed")
        db.session.rollback()
        return jsonify({"status": "error", "message": "保存失败，请稍后重试"}), 500


@growth_context_bp.route("/development/<int:assessment_id>", methods=["DELETE"])
@token_required
def delete_development(current_user, assessment_id):
    item = (
        DevelopmentAssessment.query.join(Baby, Baby.id == DevelopmentAssessment.baby_id)
        .filter(DevelopmentAssessment.id == assessment_id, Baby.user_id == current_user.id)
        .first()
    )
    if not item:
        return jsonify({"status": "error", "message": "记录不存在或无权限"}), 404
    try:
        db.session.delete(item)
        db.session.commit()
        return jsonify({"status": "success", "message": "已删除"})
    except Exception:  # pragma: no cover
        current_app.logger.exception("delete_development failed")
        db.session.rollback()
        return jsonify({"status": "error", "message": "删除失败，请稍后重试"}), 500
