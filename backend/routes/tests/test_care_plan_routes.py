"""TDD 集成测试：个性化早产儿护理计划数据模型、API 路由、打卡闭环与 n8n AI 定制/降级。"""

from datetime import date, datetime
import pytest
from flask_jwt_extended import create_access_token

from models import db
from models.baby import Baby
from models.growth import GrowthRecord
from models.user import User


def _setup_routes(app):
    from routes.care_plan import care_plan_bp

    if "care_plan" not in app.blueprints:
        app.register_blueprint(care_plan_bp, url_prefix="/api")
    with app.app_context():
        db.create_all()


def _create_user_and_baby(app, phone="13800000011", gest_weeks=33):
    with app.app_context():
        user = User(phone=phone, name="测试家长")
        db.session.add(user)
        db.session.flush()
        baby = Baby(
            user_id=user.id,
            name="芽芽",
            gender="女",
            birthday=date(2026, 7, 15),
            gestational_weeks=gest_weeks,
        )
        db.session.add(baby)
        db.session.flush()
        db.session.add_all(
            [
                GrowthRecord(
                    baby_id=baby.id,
                    metric="weight",
                    value=5.00,
                    unit="kg",
                    recorded_at=datetime(2026, 11, 23, 8, 0, 0),
                ),
                GrowthRecord(
                    baby_id=baby.id,
                    metric="weight",
                    value=5.12,
                    unit="kg",
                    recorded_at=datetime(2026, 12, 7, 8, 0, 0),
                ),
            ]
        )
        db.session.commit()
        token = create_access_token(identity=str(user.id))
        return user.id, baby.id, {"Authorization": f"Bearer {token}"}


def test_care_profile_upsert_and_ownership_isolation(app, client):
    _setup_routes(app)
    _, baby_id, headers = _create_user_and_baby(app, phone="13800000021")
    _, other_baby_id, _ = _create_user_and_baby(app, phone="13800000022")

    # 未授权 401，越权访问他人宝宝 404
    assert client.get(f"/api/babies/{baby_id}/care-profile").status_code == 401
    assert client.get(f"/api/babies/{other_baby_id}/care-profile", headers=headers).status_code == 404

    # 首次读取尚未建档
    init_resp = client.get(f"/api/babies/{baby_id}/care-profile", headers=headers)
    assert init_resp.status_code == 200
    assert init_resp.get_json()["data"]["hasProfile"] is False

    # 保存专项护理档案
    put_resp = client.put(
        f"/api/babies/{baby_id}/care-profile",
        headers=headers,
        json={
            "birthWeightG": 1850,
            "birthLengthCm": 43.5,
            "birthHeadCm": 30.2,
            "dischargeDate": "2026-08-05",
            "feedingMode": "mixed",
            "fortificationPlan": "hmf_half",
            "complications": ["bpd"],
            "capabilities": {"can_feed_100ml_3h": True},
        },
    )
    assert put_resp.status_code == 200
    prof = put_resp.get_json()["data"]["profile"]
    assert prof["birthWeightG"] == 1850
    assert prof["feedingMode"] == "mixed"
    assert prof["complications"] == ["bpd"]
    assert prof["capabilities"]["can_feed_100ml_3h"] is True


def test_generate_plan_with_ai_customization_and_timeout_fallback(app, client, monkeypatch):
    _setup_routes(app)
    _, baby_id, headers = _create_user_and_baby(app, phone="13800000031")

    client.put(
        f"/api/babies/{baby_id}/care-profile",
        headers=headers,
        json={
            "birthWeightG": 1850,
            "feedingMode": "mixed",
            "fortificationPlan": "hmf_half",
            "capabilities": {"can_feed_100ml_3h": True},
        },
    )

    # 1. 未配置 n8n webhook 时：自动走确定性规则兜底，200 成功返回
    app.config["N8N_CARE_PLAN_WEBHOOK_URL"] = ""
    fallback_resp = client.post(
        f"/api/babies/{baby_id}/care-plans/generate",
        headers=headers,
        json={
            "referenceDate": "2026-12-07",
            "checkin": {
                "feedingDurationMinutes": 35,
                "suckingIssue": "weak_or_intermittent",
                "wetDiapersPerDay": 6,
            },
        },
    )
    assert fallback_resp.status_code == 201
    plan_1 = fallback_resp.get_json()["data"]["plan"]
    assert plan_1["riskLevel"] == "orange"
    assert plan_1["aiGenerated"] is False
    assert plan_1["reviewDueAt"] is not None

    # 2. 配置 n8n webhook 且正常返回结构化 5 大重点：采用 AI 个性化文案，但锁死风险等级与奶量
    import utils.care_plan_ai as ai_module

    app.config["N8N_CARE_PLAN_WEBHOOK_URL"] = "https://flows.pinf.top/webhook/care-plan"
    monkeypatch.setattr(
        ai_module,
        "_post_care_plan_webhook",
        lambda url, payload, auth, timeout: {
            "weeklyFocus": {
                "feedingObservation": "AI定制：芽芽单次吃奶超35分钟易疲劳，建议先亲喂15分钟再慢流速奶瓶补授。",
                "growthMonitoring": "AI定制：近两周周均增重偏慢，本周固定晨起空腹复测体重。",
                "homeCareTasks": "AI定制：优先完成连续3天喂养日记，白天安排2次清醒俯卧抬头。",
                "riskObservation": "AI定制：重点留意吃奶时有无呛咳和湿尿布是否满6片。",
                "followUpAdvice": "AI定制：48小时内居家复评，预约2周内早产儿随访门诊复核半量强化方案。",
            }
        },
    )

    ai_resp = client.post(
        f"/api/babies/{baby_id}/care-plans/generate",
        headers=headers,
        json={
            "referenceDate": "2026-12-07",
            "checkin": {
                "feedingDurationMinutes": 35,
                "suckingIssue": "weak_or_intermittent",
            },
        },
    )
    assert ai_resp.status_code == 201
    plan_2 = ai_resp.get_json()["data"]["plan"]
    assert plan_2["aiGenerated"] is True
    assert plan_2["riskLevel"] == "orange"
    assert "AI定制：芽芽" in plan_2["planContent"]["weeklyFocus"]["feedingObservation"]

    # 3. 验证历史版本留痕（plan_1 自动归档为 inactive，plan_2 为 active）
    hist_resp = client.get(f"/api/babies/{baby_id}/care-plans/history", headers=headers)
    assert hist_resp.status_code == 200
    items = hist_resp.get_json()["data"]
    assert len(items) == 2
    assert items[0]["id"] == plan_2["id"] and items[0]["isActive"] is True
    assert items[1]["id"] == plan_1["id"] and items[1]["isActive"] is False

    # 4. n8n 抛异常或超时：不报错，无缝回退确定性方案
    def _boom(*args, **kwargs):
        raise TimeoutError("n8n timeout")

    monkeypatch.setattr(ai_module, "_post_care_plan_webhook", _boom)
    timeout_resp = client.post(
        f"/api/babies/{baby_id}/care-plans/generate",
        headers=headers,
        json={"referenceDate": "2026-12-07", "checkin": {}},
    )
    assert timeout_resp.status_code == 201
    assert timeout_resp.get_json()["data"]["plan"]["aiGenerated"] is False


def test_red_signal_skips_ai_and_task_checkin_daily_and_weekly(app, client, monkeypatch):
    _setup_routes(app)
    user_id, baby_id, headers = _create_user_and_baby(app, phone="13800000041")

    # 红色信号必须跳过 AI 调用直接熔断
    import utils.care_plan_ai as ai_module

    called = {"count": 0}
    app.config["N8N_CARE_PLAN_WEBHOOK_URL"] = "https://flows.pinf.top/webhook/care-plan"
    monkeypatch.setattr(
        ai_module,
        "_post_care_plan_webhook",
        lambda *a, **k: called.__setitem__("count", called["count"] + 1),
    )

    red_resp = client.post(
        f"/api/babies/{baby_id}/care-plans/generate",
        headers=headers,
        json={"referenceDate": "2026-12-07", "checkin": {"temperatureC": 38.2}},
    )
    assert red_resp.status_code == 201
    assert called["count"] == 0
    assert red_resp.get_json()["data"]["plan"]["pauseRoutinePlan"] is True

    # 生成一份常规计划并验证每日任务 + 每周任务打卡闭环
    app.config["N8N_CARE_PLAN_WEBHOOK_URL"] = ""
    normal_resp = client.post(
        f"/api/babies/{baby_id}/care-plans/generate",
        headers=headers,
        json={"referenceDate": "2026-12-07", "checkin": {"wetDiapersPerDay": 7}},
    )
    plan = normal_resp.get_json()["data"]["plan"]
    plan_id = plan["id"]
    first_daily = plan["planContent"]["dailyTasks"][0]["id"]
    first_weekly = plan["planContent"]["weeklyTasks"][0]["id"]

    t1 = client.post(
        f"/api/care-plans/{plan_id}/tasks/toggle",
        headers=headers,
        json={"taskCode": first_daily, "completed": True, "recordValue": "36.8℃", "date": "2026-12-07"},
    )
    assert t1.status_code == 200
    assert t1.get_json()["data"]["taskProgress"]["dailyCompletedCount"] == 1

    t2 = client.post(
        f"/api/care-plans/{plan_id}/tasks/toggle",
        headers=headers,
        json={"taskCode": first_weekly, "completed": True, "date": "2026-12-07"},
    )
    assert t2.status_code == 200
    assert t2.get_json()["data"]["taskProgress"]["weeklyCompletedCount"] == 1

    curr = client.get(f"/api/babies/{baby_id}/care-plans/current?date=2026-12-07", headers=headers)
    assert curr.status_code == 200
    progress = curr.get_json()["data"]["taskProgress"]
    assert progress["dailyCompletedCount"] == 1
    assert progress["weeklyCompletedCount"] == 1

    # 验证共享给 RAG 问答模块的健康摘要函数
    from utils.care_plan_service import get_baby_health_summary

    with app.app_context():
        summary = get_baby_health_summary(baby_id, user_id=user_id)
        assert summary is not None
        assert "芽芽" in summary["promptText"]
        assert "矫正月龄" in summary["promptText"]
