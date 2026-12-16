"""生长监测与智能预警 API。

对照前端已有的 `/api/babies/<id>/growth`（增删改查），这里补的是「评估」侧接口：

    POST /api/babies/<id>/growth/assessment   完整评估（清洗 + Z + 三级预警 + 预测 + 风险 + 解读）
    GET  /api/babies/<id>/growth/alert        只要预警结论（轻量，列表页用）
    GET  /api/growth/standards                生长标准数据自检结果
    POST /api/growth/preview                  不落库的试算（新用户录入前预览、测试用）

喂养与发育数据目前由护理端另行采集（潘莹/吴颖负责特征清单，黎子滢负责模板），
因此在接口里以可选 body 传入；缺省时只按生长维度评估，不阻塞主流程。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, request

from models import db
from models.baby import Baby
from models.development_assessment import DevelopmentAssessment
from models.feeding_log import FeedingLog
from models.growth import GrowthRecord
from services.growth import AlertRules, evaluate_baby, validation
from utils.auth import token_required

growth_alert_bp = Blueprint("growth_alert", __name__)

_CONTEXT_FIELDS = {
    "feeding": {
        "poor_feeding_days", "breast_refusal", "choking",
        "vomiting", "intake_mismatch", "note",
    },
    "development": {
        "motor_delay", "fine_motor_delay", "language_delay",
        "social_delay", "abnormal_signs", "note",
    },
}


def _check_baby(baby_id, user_id):
    return Baby.query.filter_by(id=baby_id, user_id=user_id).first()


def _records_payload(baby_id: int) -> list[dict]:
    records = (
        GrowthRecord.query.filter_by(baby_id=baby_id)
        .order_by(GrowthRecord.recorded_at.asc())
        .all()
    )
    return [
        {
            "id": r.id,
            "metric": r.metric,
            "value": r.value,
            "unit": r.unit,
            "recordedAt": r.recorded_at.isoformat(),
            "note": r.note,
        }
        for r in records
    ]


_FALSY_TEXTS = {"0", "false", "no", "off", ""}


def _as_bool(value) -> bool:
    """JSON 里是布尔，查询参数里是字符串——"0"/"false" 必须当成假。"""
    if isinstance(value, str):
        return value.strip().lower() not in _FALSY_TEXTS
    return bool(value)


def _body_context() -> dict:
    body = request.get_json(silent=True) or {}
    if not body and request.args:
        # GET 没有请求体，用查询参数兜底，让轻量接口也能按需传 horizonWeeks / withNarrative
        body = dict(request.args)
    out = {}
    for key, allowed in _CONTEXT_FIELDS.items():
        raw = body.get(key) or {}
        if not isinstance(raw, dict):
            raw = {}
        out[key] = {k: v for k, v in raw.items() if k in allowed}
    out["with_narrative"] = _as_bool(body.get("withNarrative", False))
    out["horizon_weeks"] = int(body.get("horizonWeeks", 4) or 4)
    # 默认从库里自动读喂养日记与发育评估；显式关闭可只按「调用方传的上下文」评估
    out["use_stored_context"] = _as_bool(body.get("useStoredContext", True))
    rules = body.get("rules")
    out["rules"] = AlertRules.from_dict(rules) if isinstance(rules, dict) else None
    return out


def _stored_context(baby_id: int, days: int = 30) -> tuple[list[dict], list[dict]]:
    """取最近 N 天的喂养日记与最近若干次发育评估，转成纯字典交给聚合层。"""
    try:
        since = date.today() - timedelta(days=days)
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
        return [x.to_dict() for x in logs], [x.to_dict() for x in devs]
    except Exception:  # pragma: no cover - 上下文读不到不应让整次评估失败
        db.session.rollback()
        return [], []


def _evaluate_from_db(baby: Baby, ctx: dict, now: datetime | None = None) -> dict:
    feeding_logs, dev_assessments = (
        _stored_context(baby.id) if ctx.get("use_stored_context", True) else ([], [])
    )
    return evaluate_baby(
        birthday=baby.birthday,
        gender=baby.gender or "男",
        gestational_weeks=baby.gestational_weeks,
        due_date=baby.due_date,
        records=_records_payload(baby.id),
        feeding=ctx["feeding"],
        development=ctx["development"],
        feeding_logs=feeding_logs,
        development_assessments=dev_assessments,
        rules=ctx["rules"],
        horizon_weeks=ctx["horizon_weeks"],
        with_narrative=ctx["with_narrative"],
        now=now,
    )


@growth_alert_bp.route("/babies/<int:baby_id>/growth/assessment", methods=["POST", "GET"])
@token_required
def growth_assessment(current_user, baby_id):
    baby = _check_baby(baby_id, current_user.id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    try:
        result = _evaluate_from_db(baby, _body_context())
        return jsonify({"status": "success", "data": result})
    except Exception as exc:  # pragma: no cover - 兜底，避免评估链路异常打断前端
        db.session.rollback()
        return jsonify({"status": "error", "message": f"评估失败: {exc}"}), 500


@growth_alert_bp.route("/babies/<int:baby_id>/growth/alert", methods=["GET"])
@token_required
def growth_alert_only(current_user, baby_id):
    """轻量接口：只返回预警等级与触发原因，供列表页/推送使用。"""
    baby = _check_baby(baby_id, current_user.id)
    if not baby:
        return jsonify({"status": "error", "message": "宝宝不存在或无权限"}), 404

    try:
        result = _evaluate_from_db(baby, _body_context())
        return jsonify({
            "status": "success",
            "data": {
                "alert": result["alert"],
                "risk": result["risk"],
                "standard": result["standard"],
                "actions": result["actions"],
            },
        })
    except Exception as exc:  # pragma: no cover
        return jsonify({"status": "error", "message": f"评估失败: {exc}"}), 500


@growth_alert_bp.route("/growth/standards", methods=["GET"])
def growth_standards_health():
    """生长标准数据自检：供运维/开发确认内置 LMS 表是否可信。"""
    return jsonify({"status": "success", "data": validation.summary()})


@growth_alert_bp.route("/growth/preview", methods=["POST"])
@token_required
def growth_preview(current_user):
    """不落库试算。请求体：

        {
          "birthday": "2026-05-01",
          "gender": "男",
          "gestationalWeeks": 30,
          "dueDate": "2026-07-10",
          "records": [{"metric":"weight","value":1.25,"unit":"kg","recordedAt":"..."}],
          "feeding": {...}, "development": {...},
          "withNarrative": true, "horizonWeeks": 4, "rules": {...}
        }
    """
    body = request.get_json(silent=True) or {}
    required = ("birthday", "records")
    missing = [k for k in required if not body.get(k)]
    if missing:
        return jsonify({"status": "error", "message": f"缺少字段: {', '.join(missing)}"}), 400

    ctx = _body_context()
    try:
        result = evaluate_baby(
            birthday=body["birthday"],
            gender=body.get("gender", "男"),
            gestational_weeks=body.get("gestationalWeeks"),
            due_date=body.get("dueDate"),
            records=body["records"],
            feeding=ctx["feeding"],
            development=ctx["development"],
            rules=ctx["rules"],
            horizon_weeks=ctx["horizon_weeks"],
            with_narrative=ctx["with_narrative"],
        )
        return jsonify({"status": "success", "data": result})
    except Exception as exc:
        return jsonify({"status": "error", "message": f"试算失败: {exc}"}), 400
