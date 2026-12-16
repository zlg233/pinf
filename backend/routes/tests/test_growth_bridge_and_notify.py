"""集成测试：care_bridge 双向打通照护计划 + notify 三级预警推送挂线。"""

from datetime import date, datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token

from models import db
from models.baby import Baby
from models.care_plan import CarePlan
from models.feeding_log import FeedingLog
from models.growth import GrowthRecord
from models.notification_subscription import NotificationSubscription
from models.user import User


@pytest.fixture
def app_ctx(app):
    from routes.care_plan import care_plan_bp
    from routes.growth import growth_bp
    from routes.growth_alert import growth_alert_bp
    from routes.growth_context import growth_context_bp
    from routes.settings import settings_bp

    for name, bp in (
        ("growth", growth_bp),
        ("growth_alert", growth_alert_bp),
        ("growth_context", growth_context_bp),
        ("care_plan", care_plan_bp),
        ("settings", settings_bp),
    ):
        if name not in app.blueprints:
            app.register_blueprint(bp, url_prefix="/api")

    with app.app_context():
        db.create_all()
    return app


def _make_family(app, *, phone="13800008801", openid=None):
    with app.app_context():
        user = User(phone=phone, name="联动测试家长", wx_openid=openid)
        db.session.add(user)
        db.session.flush()
        baby = Baby(
            user_id=user.id,
            name="小满",
            gender="男",
            birthday=date(2026, 5, 1),
            gestational_weeks=30,
        )
        db.session.add(baby)
        db.session.flush()
        db.session.commit()
        token = create_access_token(identity=str(user.id))
        return {
            "user_id": user.id,
            "baby_id": baby.id,
            "headers": {"Authorization": f"Bearer {token}"},
        }


def _add_healthy_growth(app, baby_id):
    plan = [
        (date(2026, 8, 3), 4.00, 53.8, 36.7),
        (date(2026, 9, 2), 4.70, 57.7, 38.7),
        (date(2026, 10, 3), 5.52, 60.9, 40.2),
        (date(2026, 11, 28), 6.82, 65.1, 42.1),
    ]
    with app.app_context():
        for d, w, h, hc in plan:
            for metric, value, unit in (("weight", w, "kg"), ("height", h, "cm"), ("head", hc, "cm")):
                db.session.add(
                    GrowthRecord(
                        baby_id=baby_id,
                        metric=metric,
                        value=value,
                        unit=unit,
                        recorded_at=datetime(d.year, d.month, d.day),
                    )
                )
        db.session.commit()


def test_care_plan_auto_imports_feeding_logs_via_bridge(app_ctx):
    """未显式传 checkin 时，照护计划应通过 care_bridge 自动消费最近喂养日记；显式传参优先。"""
    from utils.care_plan_service import generate_and_save_baby_care_plan

    info = _make_family(app_ctx, phone="13800008802")
    _add_healthy_growth(app_ctx, info["baby_id"])

    ref_day = date(2026, 12, 1)
    with app_ctx.app_context():
        db.session.add_all([
            FeedingLog(
                baby_id=info["baby_id"],
                user_id=info["user_id"],
                record_date=ref_day - timedelta(days=1),
                total_volume_ml=480,
                refusal=True,
            ),
            FeedingLog(
                baby_id=info["baby_id"],
                user_id=info["user_id"],
                record_date=ref_day,
                total_volume_ml=460,
                refusal=True,
            ),
        ])
        db.session.commit()

        baby = db.session.get(Baby, info["baby_id"])
        plan = generate_and_save_baby_care_plan(
            user_id=info["user_id"],
            baby=baby,
            checkin=None,
            reference_date=ref_day,
        )
        assert plan.input_snapshot["checkin"]["refused_meals_count"] == 2
        assert plan.risk_level == "red"

        # 调用方显式传入 refused_meals_count=0 时优先覆盖自动回流
        override_plan = generate_and_save_baby_care_plan(
            user_id=info["user_id"],
            baby=baby,
            checkin={"refused_meals_count": 0},
            reference_date=ref_day,
        )
        assert override_plan.input_snapshot["checkin"]["refused_meals_count"] == 0


def test_growth_assessment_and_alert_include_unified_risk(app_ctx):
    """当照护计划判红而生长曲线绿时，assessment 与 alert 均返回 merged unifiedRisk。"""
    info = _make_family(app_ctx, phone="13800008803")
    _add_healthy_growth(app_ctx, info["baby_id"])
    with app_ctx.app_context():
        plan = CarePlan(
            user_id=info["user_id"],
            subject_type="baby",
            subject_id=info["baby_id"],
            stage_code="S2",
            risk_level="red",
            nutrition_risk_category="high",
            pause_routine_plan=True,
            ai_generated=False,
            input_snapshot={},
            plan_content={
                "triggeredSignals": [{"title": "连续拒奶", "level": "red"}],
            },
            is_active=True,
        )
        db.session.add(plan)
        db.session.commit()

    client = app_ctx.test_client()
    res_full = client.get(f"/api/babies/{info['baby_id']}/growth/assessment", headers=info["headers"])
    assert res_full.status_code == 200
    full_data = res_full.get_json()["data"]
    assert full_data["unifiedRisk"]["level"] == "red"
    assert full_data["unifiedRisk"]["diverged"] is True
    assert full_data["unifiedRisk"]["sources"] == {"growth": "green", "carePlan": "red"}

    res_alert = client.get(f"/api/babies/{info['baby_id']}/growth/alert", headers=info["headers"])
    assert res_alert.status_code == 200
    alert_data = res_alert.get_json()["data"]
    assert alert_data["unifiedRisk"]["level"] == "red"
    assert alert_data["unifiedRisk"]["sources"]["carePlan"] == "red"


def test_growth_write_dispatches_safely_without_template_id(app_ctx):
    """未配置 WECHAT_MP_TEMPLATE_GROWTH 时，写入极低体重触发红灯仍正常返回 200 且不报错。"""
    from services.growth.alert_dispatch import dispatch_growth_alert

    info = _make_family(app_ctx, phone="13800008804", openid="openid_no_tpl")
    app_ctx.config["WECHAT_MP_TEMPLATE_GROWTH"] = ""
    client = app_ctx.test_client()

    resp = client.post(
        f"/api/babies/{info['baby_id']}/growth",
        json={"metric": "weight", "value": 1.2, "unit": "kg", "recordedAt": "2026-11-28T09:00:00"},
        headers=info["headers"],
    )
    assert resp.status_code == 200

    with app_ctx.app_context():
        baby = db.session.get(Baby, info["baby_id"])
        user = db.session.get(User, info["user_id"])
        outcome = dispatch_growth_alert(baby, user, now=datetime(2026, 12, 1, 10, 0))
        assert outcome["dispatched"] is False
        assert outcome["reason"] == "template_not_configured"


def test_growth_alert_dispatch_sends_red_immediately_with_dedupe_and_queues_orange(app_ctx, monkeypatch):
    """红灯即时发送订阅消息并同日去重；橙灯入队等待调度器发送。"""
    import utils.wechat_mp_subscribe as subscribe_mod
    from services.growth.alert_dispatch import dispatch_growth_alert
    from utils.notification_scheduler import process_due_subscriptions

    sent_calls = []

    def fake_send(touser, template_id, page, data):
        sent_calls.append({"touser": touser, "template_id": template_id, "page": page, "data": data})
        return {"errcode": 0, "errmsg": "ok"}

    monkeypatch.setattr(subscribe_mod, "send_subscribe_message", fake_send)
    app_ctx.config["WECHAT_MP_TEMPLATE_GROWTH"] = "tpl_growth_001"

    # 1. 红灯场景：极低体重 Z < -3
    red_family = _make_family(app_ctx, phone="13800008805", openid="openid_red")
    with app_ctx.app_context():
        db.session.add(
            GrowthRecord(
                baby_id=red_family["baby_id"],
                metric="weight",
                value=1.2,
                unit="kg",
                recorded_at=datetime(2026, 11, 28, 9, 0),
            )
        )
        db.session.commit()
        baby = db.session.get(Baby, red_family["baby_id"])
        user = db.session.get(User, red_family["user_id"])

        now = datetime(2026, 12, 1, 10, 0)
        first = dispatch_growth_alert(baby, user, now=now)
        assert first["dispatched"] is True
        assert first["mode"] == "immediate"
        assert len(sent_calls) == 1
        assert sent_calls[0]["touser"] == "openid_red"
        assert sent_calls[0]["template_id"] == "tpl_growth_001"
        assert set(sent_calls[0]["data"].keys()) == {"thing1", "thing2", "thing3", "time8"}
        assert all(isinstance(v, dict) and "value" in v for v in sent_calls[0]["data"].values())
        assert NotificationSubscription.query.filter_by(
            baby_id=baby.id, channel="wechat_mp_growth", status="sent"
        ).count() == 1

        # 同日重复触发 -> 去重不重发
        second = dispatch_growth_alert(baby, user, now=now)
        assert second["dispatched"] is False
        assert second["reason"] == "deduped"
        assert len(sent_calls) == 1

    # 2. 橙灯场景：单点中度偏低 (-3 <= Z < -2)，触发 Z_MODERATE_LOW (orange)
    orange_family = _make_family(app_ctx, phone="13800008806", openid="openid_orange")
    with app_ctx.app_context():
        db.session.add(
            GrowthRecord(
                baby_id=orange_family["baby_id"],
                metric="weight",
                value=5.15,
                unit="kg",
                recorded_at=datetime(2026, 11, 28, 9, 0),
            )
        )
        db.session.commit()
        baby = db.session.get(Baby, orange_family["baby_id"])
        user = db.session.get(User, orange_family["user_id"])

        queued = dispatch_growth_alert(baby, user, now=datetime(2026, 12, 1, 10, 0))
        assert queued["dispatched"] is True
        assert queued["mode"] == "queued"
        assert len(sent_calls) == 1  # 未立即发，只入队
        sub = NotificationSubscription.query.filter_by(
            baby_id=baby.id, channel="wechat_mp_growth", status="pending"
        ).first()
        assert sub is not None
        sub.remind_time = datetime.utcnow() - timedelta(minutes=1)
        db.session.commit()

    # 调度器扫描到期订阅 -> 发送并标记 sent
    process_due_subscriptions(app_ctx)
    with app_ctx.app_context():
        assert len(sent_calls) == 2
        assert sent_calls[1]["touser"] == "openid_orange"
        sub_after = NotificationSubscription.query.filter_by(
            baby_id=orange_family["baby_id"], channel="wechat_mp_growth"
        ).first()
        assert sub_after.status == "sent"


def test_settings_features_exposes_growth_template_id(app_ctx):
    """/api/settings/features 透出 WECHAT_MP_TEMPLATE_GROWTH 供小程序动态拉取订阅授权。"""
    client = app_ctx.test_client()

    app_ctx.config["WECHAT_MP_TEMPLATE_GROWTH"] = ""
    res_empty = client.get("/api/settings/features")
    assert res_empty.status_code == 200
    assert res_empty.get_json()["data"]["growth_alert_template_id"] == ""

    app_ctx.config["WECHAT_MP_TEMPLATE_GROWTH"] = "aoZOanbD9LuzEhkyWZE9GHIDz41QoFfdRm3hxfVoCvw"
    res_set = client.get("/api/settings/features")
    assert res_set.status_code == 200
    assert (
        res_set.get_json()["data"]["growth_alert_template_id"]
        == "aoZOanbD9LuzEhkyWZE9GHIDz41QoFfdRm3hxfVoCvw"
    )
