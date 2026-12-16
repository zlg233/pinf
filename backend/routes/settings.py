from flask import Blueprint, current_app, jsonify
from utils.sms_provider import is_sms_login_enabled

settings_bp = Blueprint("settings", __name__)


@settings_bp.route("/settings/features", methods=["GET"])
def get_features():
    """返回前端功能开关状态，供前端控制页面/入口可见性。"""
    cfg = current_app.config
    return jsonify({
        "status": "success",
        "data": {
            "ai_qa": bool(cfg.get("FEATURE_AI_QA", True)),
            "classroom_video": bool(cfg.get("FEATURE_CLASSROOM_VIDEO", True)),
            "classroom_article": bool(cfg.get("FEATURE_CLASSROOM_ARTICLE", True)),
            "sms_login": is_sms_login_enabled(cfg),
            "growth_alert_template_id": (cfg.get("WECHAT_MP_TEMPLATE_GROWTH") or "").strip(),
        },
    })
