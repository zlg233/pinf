"""喂养日记 / 发育评估接口与「自动进入风险评估」链路的测试。

这一组测的不是单个接口能不能返回 200，而是**数据有没有真的走到风险引擎里**：
录进去的喂养日记，会不会改变 `assessment` 接口给出的风险等级。
"""

from datetime import date, datetime, timedelta

import pytest
from flask_jwt_extended import create_access_token

from models import db
from models.baby import Baby
from models.development_assessment import DevelopmentAssessment
from models.feeding_log import FeedingLog
from models.growth import GrowthRecord
from models.user import User

BIRTHDAY = date(2026, 5, 1)
NOW = datetime(2026, 12, 1, 12, 0, 0)


@pytest.fixture
def app_ctx(app):
    from routes.growth_alert import growth_alert_bp
    from routes.growth_context import growth_context_bp

    if "growth_context" not in app.blueprints:
        app.register_blueprint(growth_context_bp, url_prefix="/api")
    if "growth_alert" not in app.blueprints:
        app.register_blueprint(growth_alert_bp, url_prefix="/api")
    with app.app_context():
        db.create_all()
    return app


def _make_family(app):
    with app.app_context():
        user = User(phone="13800009901", name="喂养测试家长")
        db.session.add(user)
        db.session.flush()
        baby = Baby(
            user_id=user.id,
            name="小满",
            gender="男",
            birthday=BIRTHDAY,
            gestational_weeks=30,
        )
        db.session.add(baby)
        db.session.flush()
        db.session.commit()
        token = create_access_token(identity=str(user.id))
        return {"user_id": user.id, "baby_id": baby.id, "token": token}


def _auth(info):
    return {"Authorization": f"Bearer {info['token']}"}


def _add_growth_records(app, baby_id):
    plan = [
        (date(2026, 8, 3), 4.00, 53.8, 36.7),
        (date(2026, 9, 2), 4.70, 57.7, 38.7),
        (date(2026, 10, 3), 5.52, 60.9, 40.2),
        (date(2026, 11, 28), 6.82, 65.1, 42.1),
    ]
    with app.app_context():
        for d, w, h, hc in plan:
            for metric, value, unit in (("weight", w, "kg"), ("height", h, "cm"), ("head", hc, "cm")):
                db.session.add(GrowthRecord(
                    baby_id=baby_id, metric=metric, value=value, unit=unit,
                    recorded_at=datetime(d.year, d.month, d.day),
                ))
        db.session.commit()


def _post_feeding(client, info, **kw):
    payload = {"recordDate": "2026-11-28"}
    payload.update(kw)
    return client.post(f"/api/babies/{info['baby_id']}/feeding",
                       json=payload, headers=_auth(info))


# ---------------------------------------------------------------------------
# 喂养日记
# ---------------------------------------------------------------------------

def test_upsert_feeding_creates_record(app_ctx):
    info = _make_family(app_ctx)
    client = app_ctx.test_client()

    resp = _post_feeding(client, info, totalVolumeMl=620, feedCount=8, refusal=True)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "success"
    assert body["data"]["totalVolumeMl"] == 620
    assert body["data"]["refusal"] is True

    listed = client.get(f"/api/babies/{info['baby_id']}/feeding", headers=_auth(info)).get_json()
    assert listed["status"] == "success"
    assert len(listed["data"]) == 1


def test_upsert_feeding_same_day_overwrites(app_ctx):
    """日记语义：同一天再提交是覆盖，不是新增一条。"""
    info = _make_family(app_ctx)
    client = app_ctx.test_client()

    _post_feeding(client, info, totalVolumeMl=500)
    _post_feeding(client, info, totalVolumeMl=680, poorFeeding=True)

    listed = client.get(f"/api/babies/{info['baby_id']}/feeding", headers=_auth(info)).get_json()
    assert len(listed["data"]) == 1
    assert listed["data"][0]["totalVolumeMl"] == 680
    assert listed["data"][0]["poorFeeding"] is True


def test_feeding_rejects_unknown_type_and_bad_date(app_ctx):
    info = _make_family(app_ctx)
    client = app_ctx.test_client()

    assert _post_feeding(client, info, feedType="soda").status_code == 400
    resp = client.post(f"/api/babies/{info['baby_id']}/feeding",
                       json={"recordDate": "不是日期"}, headers=_auth(info))
    assert resp.status_code == 400


def test_feeding_clamps_out_of_range_values(app_ctx):
    """异常大的奶量要被夹住，不能原样入库。"""
    info = _make_family(app_ctx)
    client = app_ctx.test_client()

    body = _post_feeding(client, info, totalVolumeMl=99999, vomitingCount=999).get_json()
    assert body["data"]["totalVolumeMl"] == 3000.0
    assert body["data"]["vomitingCount"] == 30


def test_delete_feeding(app_ctx):
    info = _make_family(app_ctx)
    client = app_ctx.test_client()

    log_id = _post_feeding(client, info).get_json()["data"]["id"]
    resp = client.delete(f"/api/feeding/{log_id}", headers=_auth(info))
    assert resp.status_code == 200
    listed = client.get(f"/api/babies/{info['baby_id']}/feeding", headers=_auth(info)).get_json()
    assert listed["data"] == []


def test_feeding_isolated_between_users(app_ctx):
    """越权访问别人的宝宝必须 404。"""
    info = _make_family(app_ctx)
    client = app_ctx.test_client()
    with app_ctx.app_context():
        other = User(phone="13800009902", name="别的家长")
        db.session.add(other)
        db.session.flush()
        db.session.commit()
        other_token = create_access_token(identity=str(other.id))

    resp = client.post(f"/api/babies/{info['baby_id']}/feeding",
                       json={"recordDate": "2026-11-28"},
                       headers={"Authorization": f"Bearer {other_token}"})
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# 发育评估
# ---------------------------------------------------------------------------

def test_development_create_and_list(app_ctx):
    info = _make_family(app_ctx)
    client = app_ctx.test_client()

    resp = client.post(f"/api/babies/{info['baby_id']}/development", json={
        "assessedAt": "2026-11-20T10:00:00",
        "correctedAgeMonths": 4.4,
        "motorDelay": True,
        "assessedBy": "儿保门诊",
    }, headers=_auth(info))
    assert resp.status_code == 200
    assert resp.get_json()["data"]["motorDelay"] is True

    listed = client.get(f"/api/babies/{info['baby_id']}/development", headers=_auth(info)).get_json()
    assert len(listed["data"]) == 1
    assert listed["data"][0]["assessedBy"] == "儿保门诊"


# ---------------------------------------------------------------------------
# 自动进入风险评估（这组的重点）
# ---------------------------------------------------------------------------

def test_assessment_uses_stored_feeding_logs(app_ctx):
    """录进去的喂养日记应当被 assessment 自动读取，并改变风险等级。"""
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()

    base = client.get(f"/api/babies/{info['baby_id']}/growth/assessment", headers=_auth(info)).get_json()
    base_source = base["data"]["context"]["feeding"]["source"]
    assert base_source == "none"          # 还没录任何喂养日记

    for i in range(5):
        d = date(2026, 11, 24) + timedelta(days=i)
        _post_feeding(client, info, recordDate=d.isoformat(), totalVolumeMl=430,
                      poorFeeding=True, refusal=True)

    after = client.get(f"/api/babies/{info['baby_id']}/growth/assessment", headers=_auth(info)).get_json()
    ctx = after["data"]["context"]["feeding"]
    assert ctx["source"] == "auto"
    assert ctx["evidence"]["consecutivePoorFeedingDays"] == 5
    assert after["data"]["risk"]["level"] == "high"


def test_manual_feeding_context_overrides_stored(app_ctx):
    """显式传参优先于库里的记录，便于护理端做「假设性」评估。"""
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()

    _post_feeding(client, info, recordDate="2026-11-28", poorFeeding=True, refusal=True)

    resp = client.post(
        f"/api/babies/{info['baby_id']}/growth/assessment",
        json={"feeding": {"poor_feeding_days": 0}, "useStoredContext": True},
        headers=_auth(info),
    ).get_json()
    assert resp["data"]["context"]["feeding"]["source"] == "manual"


def test_stored_context_can_be_disabled(app_ctx):
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()
    _post_feeding(client, info, recordDate="2026-11-28", poorFeeding=True)

    resp = client.post(
        f"/api/babies/{info['baby_id']}/growth/assessment",
        json={"useStoredContext": False},
        headers=_auth(info),
    ).get_json()
    assert resp["data"]["context"]["feeding"]["source"] == "none"


def test_assessment_still_works_without_feeding_tables_data(app_ctx):
    """没有任何喂养/发育数据时，评估链路不能报错，只能降级为纯生长维度。"""
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()

    resp = client.get(f"/api/babies/{info['baby_id']}/growth/assessment", headers=_auth(info))
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["context"]["feeding"]["source"] == "none"
    assert data["context"]["development"]["source"] == "none"
    assert data["alert"]["level"] in ("green", "yellow", "orange", "red")
    assert data["coverage"]["byMetric"]["weight"]["total"] > 0


# ---------------------------------------------------------------------------
# GET 查询参数
# ---------------------------------------------------------------------------

def test_get_assessment_honours_query_params(app_ctx):
    """评估走 GET 时没有请求体，选项必须能从查询参数传进来。

    前端服务层就是这么调的（`fetchGrowthAssessment`），
    这里钉住「GET + query」这条路径，避免参数被静默忽略。
    """
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()

    resp = client.get(
        f"/api/babies/{info['baby_id']}/growth/assessment?horizonWeeks=8&withNarrative=0",
        headers=_auth(info),
    )
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["forecast"]["weight"]["horizonWeeks"] == 8
    assert data["forecast"]["weight"]["points"][-1]["week"] == 8
    assert "narrative" not in data


def test_query_false_text_is_not_truthy(app_ctx):
    """`"0"` / `"false"` 这类查询参数必须当成假值。

    旧实现用 bool(body.get(...))，字符串 "0" 是非空串会被判为真，
    结果前端传 useStoredContext=0 仍然读了库里的喂养记录。
    """
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()
    _post_feeding(client, info, recordDate="2026-11-28", poorFeeding=True)

    resp = client.get(
        f"/api/babies/{info['baby_id']}/growth/assessment?useStoredContext=0",
        headers=_auth(info),
    )
    assert resp.status_code == 200
    assert resp.get_json()["data"]["context"]["feeding"]["source"] == "none"


def test_get_ignores_malformed_query_text(app_ctx):
    """查询参数里的非对象上下文（如 feeding=1）不能把评估打挂。"""
    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()

    resp = client.get(
        f"/api/babies/{info['baby_id']}/growth/assessment?feeding=1&development=abc",
        headers=_auth(info),
    )
    assert resp.status_code == 200
    data = resp.get_json()["data"]
    assert data["alert"]["level"] in ("green", "yellow", "orange", "red")


# ---------------------------------------------------------------------------
# 级联删除：删宝宝 / 删账号不能因新表外键报错或留下孤儿行
# ---------------------------------------------------------------------------

def _post_development(client, info, **kw):
    payload = {"assessedAt": "2026-11-28T10:00:00", "motorDelay": True}
    payload.update(kw)
    return client.post(
        f"/api/babies/{info['baby_id']}/development", json=payload, headers=_auth(info)
    )


def test_delete_baby_cascades_feeding_and_development(app_ctx):
    """删宝宝时，喂养日记与发育评估必须一起删掉。"""
    from routes.baby import baby_bp

    if "baby" not in app_ctx.blueprints:
        app_ctx.register_blueprint(baby_bp, url_prefix="/api")

    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()
    assert _post_feeding(client, info, recordDate="2026-11-28", poorFeeding=True).status_code == 200
    assert _post_development(client, info).status_code == 200

    with app_ctx.app_context():
        assert FeedingLog.query.filter_by(baby_id=info["baby_id"]).count() == 1
        assert DevelopmentAssessment.query.filter_by(baby_id=info["baby_id"]).count() == 1

    resp = client.delete(f"/api/babies/{info['baby_id']}?force=true", headers=_auth(info))
    assert resp.status_code == 200

    with app_ctx.app_context():
        assert db.session.get(Baby, info["baby_id"]) is None
        assert FeedingLog.query.filter_by(baby_id=info["baby_id"]).count() == 0
        assert DevelopmentAssessment.query.filter_by(baby_id=info["baby_id"]).count() == 0


def test_delete_account_cascades_feeding_and_development(app_ctx):
    """删账号时，宝宝名下的喂养日记与发育评估也必须一起清掉。"""
    from routes.auth import auth_bp

    if "auth" not in app_ctx.blueprints:
        app_ctx.register_blueprint(auth_bp, url_prefix="/api")

    info = _make_family(app_ctx)
    _add_growth_records(app_ctx, info["baby_id"])
    client = app_ctx.test_client()
    assert _post_feeding(client, info, recordDate="2026-11-28", poorFeeding=True).status_code == 200
    assert _post_development(client, info).status_code == 200

    resp = client.delete("/api/auth/account?force=true", headers=_auth(info))
    assert resp.status_code == 200

    with app_ctx.app_context():
        assert db.session.get(User, info["user_id"]) is None
        assert FeedingLog.query.filter_by(user_id=info["user_id"]).count() == 0
        assert DevelopmentAssessment.query.filter_by(user_id=info["user_id"]).count() == 0


def test_model_relationships_declare_delete_orphan():
    """ORM 侧也声明级联，避免只依赖数据库外键（SQLite 默认不启用外键）。"""
    from models.baby import Baby
    from models.user import User

    for rel in (
        Baby.feeding_logs, Baby.development_assessments,
        User.feeding_logs, User.development_assessments,
    ):
        assert "delete-orphan" in rel.property.cascade
