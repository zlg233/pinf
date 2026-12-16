"""聊天接口返回结构化引用来源。

对应修复：_build_payload 不再丢弃检索命中列表，响应 data.sources 携带出处。
"""

import pytest
from flask_jwt_extended import create_access_token

import utils.rag
from models import db
from models.user import User
from routes import chat as chat_module
from routes.chat import chat_bp


class FakeRag:
    def __init__(self, hits):
        self.hits = hits

    def build_payload_message(self, question):
        if not self.hits:
            return question, []
        return f"【知识库资料】{question}", self.hits


def _register(app):
    if "chat" not in app.blueprints:
        app.register_blueprint(chat_bp, url_prefix="/api")


def _make_user(app):
    with app.app_context():
        user = User(phone="13900000001", name="测试用户")
        db.session.add(user)
        db.session.commit()
        return user.id


def _headers(app, user_id):
    with app.app_context():
        token = create_access_token(identity=str(user_id))
    return {"Authorization": f"Bearer {token}"}


def _stub_n8n(monkeypatch):
    monkeypatch.setattr(
        chat_module,
        "send_to_n8n",
        lambda payload: ({"answer": "请在一到两周内随访。"}, None),
    )


def test_命中时响应带引用来源(app, client, monkeypatch):
    _register(app)
    _stub_n8n(monkeypatch)
    monkeypatch.setattr(
        utils.rag,
        "get_rag_service",
        lambda *a, **k: FakeRag(
            [
                {
                    "content": "早产儿出院后应在一到两周内首次随访。",
                    "meta": {"title": "早产儿随访规范", "locator": "pdf:5:lines:1-9", "pdf_page": 5},
                    "score": 0.8123,
                }
            ]
        ),
    )
    user_id = _make_user(app)

    resp = client.post(
        "/api/chat/send",
        json={"content": "早产儿怎么随访"},
        headers=_headers(app, user_id),
    )

    assert resp.status_code == 200
    sources = resp.get_json()["data"]["sources"]
    assert sources == [
        {
            "id": "",
            "title": "早产儿随访规范",
            "locator": "pdf:5:lines:1-9",
            "page": 5,
            "score": 0.8123,
        }
    ]


def test_引用来源不返回片段正文(app, client, monkeypatch):
    """正文已在提示词里，响应只回出处，避免把整段资料回传客户端。"""
    _register(app)
    _stub_n8n(monkeypatch)
    monkeypatch.setattr(
        utils.rag,
        "get_rag_service",
        lambda *a, **k: FakeRag(
            [{"content": "不应出现在响应里的正文", "meta": {"title": "T"}, "score": 0.9}]
        ),
    )
    user_id = _make_user(app)

    resp = client.post(
        "/api/chat/send",
        json={"content": "随访"},
        headers=_headers(app, user_id),
    )

    assert "不应出现在响应里的正文" not in resp.get_data(as_text=True)


def test_未命中时来源为空(app, client, monkeypatch):
    _register(app)
    _stub_n8n(monkeypatch)
    monkeypatch.setattr(utils.rag, "get_rag_service", lambda *a, **k: FakeRag([]))
    user_id = _make_user(app)

    resp = client.post(
        "/api/chat/send",
        json={"content": "随访"},
        headers=_headers(app, user_id),
    )

    assert resp.status_code == 200
    assert resp.get_json()["data"]["sources"] == []


def test_检索异常不影响问答且来源为空(app, client, monkeypatch):
    _register(app)
    _stub_n8n(monkeypatch)

    class Boom:
        def build_payload_message(self, question):
            raise RuntimeError("检索炸了")

    monkeypatch.setattr(utils.rag, "get_rag_service", lambda *a, **k: Boom())
    user_id = _make_user(app)

    resp = client.post(
        "/api/chat/send",
        json={"content": "随访"},
        headers=_headers(app, user_id),
    )

    assert resp.status_code == 200
    assert resp.get_json()["data"]["sources"] == []


def test_引用来源持久化并在历史记录中返回(app, client, monkeypatch):
    _register(app)
    _stub_n8n(monkeypatch)
    monkeypatch.setattr(
        utils.rag,
        "get_rag_service",
        lambda *a, **k: FakeRag(
            [
                {
                    "id": "chunk-1",
                    "content": "早产儿出院后应定期随访。",
                    "meta": {"title": "早产儿随访规范", "locator": "pdf:8", "pdf_page": 8},
                    "score": 0.88,
                }
            ]
        ),
    )
    user_id = _make_user(app)
    headers = _headers(app, user_id)

    send_resp = client.post("/api/chat/send", json={"content": "怎么随访"}, headers=headers)
    assert send_resp.status_code == 200
    expected = [
        {
            "id": "chunk-1",
            "title": "早产儿随访规范",
            "locator": "pdf:8",
            "page": 8,
            "score": 0.88,
        }
    ]
    assert send_resp.get_json()["data"]["aiMessage"]["sources"] == expected

    history_resp = client.get("/api/chat/history", headers=headers)
    assert history_resp.status_code == 200
    messages = history_resp.get_json()["data"]
    ai_messages = [m for m in messages if m["role"] == "ai"]
    assert len(ai_messages) == 1
    assert ai_messages[0]["sources"] == expected


def test_传babyId时将宝宝健康画像注入n8n上下文且不污染聊天记录(app, client, monkeypatch):
    from datetime import date, datetime
    from models.baby import Baby
    from models.care_plan import BabyCareProfile
    from models.growth import GrowthRecord

    _register(app)
    captured = {}

    def _capture_n8n(payload):
        captured["payload"] = payload
        return {"answer": "结合宝宝当前 3.4 kg 体重与矫正月龄，建议继续观察喂养量。"}, None

    monkeypatch.setattr(chat_module, "send_to_n8n", _capture_n8n)
    monkeypatch.setattr(
        utils.rag,
        "get_rag_service",
        lambda *a, **k: FakeRag(
            [{"id": "c1", "content": "早产儿每周增重目标。", "meta": {"title": "喂养指南"}, "score": 0.9}]
        ),
    )

    user_id = _make_user(app)
    with app.app_context():
        baby = Baby(
            user_id=user_id,
            name="小豆包",
            gender="男",
            birthday=date(2026, 8, 1),
            due_date=date(2026, 9, 15),
            gestational_weeks=33,
        )
        db.session.add(baby)
        db.session.flush()
        db.session.add(
            BabyCareProfile(
                baby_id=baby.id,
                birth_weight_g=1850,
                feeding_mode="fortified_breast_milk",
                fortification_plan="hmf_full",
                complications=["bpd"],
            )
        )
        db.session.add(
            GrowthRecord(
                baby_id=baby.id,
                metric="weight",
                value=3.4,
                unit="kg",
                recorded_at=datetime(2026, 12, 1, 9, 0, 0),
            )
        )
        db.session.commit()
        baby_id = baby.id

    resp = client.post(
        "/api/chat/send",
        json={"content": "宝宝最近体重增长慢怎么办？", "babyId": baby_id},
        headers=_headers(app, user_id),
    )

    assert resp.status_code == 200
    sent_msg = captured["payload"]["message"]
    assert "当前宝宝个体健康档案" in sent_msg
    assert "勿每轮机械复述" in sent_msg
    assert "小豆包" in sent_msg
    assert "33" in sent_msg
    assert "3.4" in sent_msg
    assert sent_msg.endswith("宝宝最近体重增长慢怎么办？")
    # 聊天记录表仅保留用户原话，不写入画像或知识库文本
    assert resp.get_json()["data"]["userMessage"]["content"] == "宝宝最近体重增长慢怎么办？"


def test_build_payload将宝宝档案插在用户问题之前(app, monkeypatch):
    class MarkerRag:
        def build_payload_message(self, question):
            return f"【知识库资料】参考片段\n【用户问题】{question}", []

    monkeypatch.setattr(
        chat_module,
        "_get_baby_context_block",
        lambda uid, bid: "【当前宝宝个体健康档案（仅在与本次问题直接相关时自然参考，勿每轮机械复述）】\n档案正文",
    )
    payload, _ = chat_module._build_payload(1, "父亲如何参与母乳喂养", rag=MarkerRag(), baby_id=1)
    msg = payload["message"]
    assert msg.index("【知识库资料】") < msg.index("【当前宝宝个体健康档案")
    assert msg.endswith("\n【用户问题】父亲如何参与母乳喂养")


def test_宝宝健康画像读取异常时降级不影响问答(app, client, monkeypatch):
    from datetime import date
    from models.baby import Baby
    import utils.care_plan_service as cps

    _register(app)
    captured = {}
    monkeypatch.setattr(
        chat_module,
        "send_to_n8n",
        lambda payload: (captured.setdefault("payload", payload) and {"answer": "好的"}, None),
    )
    monkeypatch.setattr(utils.rag, "get_rag_service", lambda *a, **k: FakeRag([]))
    monkeypatch.setattr(cps, "get_baby_health_summary", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))

    user_id = _make_user(app)
    with app.app_context():
        baby = Baby(user_id=user_id, name="小豆包", birthday=date(2026, 8, 1))
        db.session.add(baby)
        db.session.commit()
        baby_id = baby.id

    resp = client.post(
        "/api/chat/send",
        json={"content": "喝奶吐奶正常吗", "babyId": baby_id},
        headers=_headers(app, user_id),
    )
    assert resp.status_code == 200
    assert "喝奶吐奶正常吗" in captured["payload"]["message"]


def test_session_key按宝宝隔离且清空会话后自动轮换(app, client, monkeypatch):
    from datetime import date
    from models.baby import Baby

    _register(app)
    sent_payloads = []

    def _capture_n8n(payload):
        sent_payloads.append(payload)
        return {"answer": "收到"}, None

    monkeypatch.setattr(chat_module, "send_to_n8n", _capture_n8n)
    monkeypatch.setattr(utils.rag, "get_rag_service", lambda *a, **k: FakeRag([]))

    user_id = _make_user(app)
    with app.app_context():
        baby_a = Baby(user_id=user_id, name="大宝", birthday=date(2026, 8, 1))
        baby_b = Baby(user_id=user_id, name="二宝", birthday=date(2026, 9, 1))
        db.session.add_all([baby_a, baby_b])
        db.session.commit()
        baby_a_id, baby_b_id = baby_a.id, baby_b.id

    headers = _headers(app, user_id)

    # 同一宝宝连续两轮复用相同 session_key
    r1 = client.post("/api/chat/send", json={"content": "第1问", "babyId": baby_a_id}, headers=headers)
    r2 = client.post("/api/chat/send", json={"content": "第2问", "babyId": baby_a_id}, headers=headers)
    assert r1.status_code == 200 and r2.status_code == 200
    key_a1 = sent_payloads[0]["session_key"]
    key_a2 = sent_payloads[1]["session_key"]
    assert key_a1.startswith(f"u{user_id}:b{baby_a_id}:s")
    assert key_a1 == key_a2

    # 切换宝宝 -> session_key 隔离
    r3 = client.post("/api/chat/send", json={"content": "二宝第1问", "babyId": baby_b_id}, headers=headers)
    assert r3.status_code == 200
    key_b1 = sent_payloads[2]["session_key"]
    assert f":b{baby_b_id}:s" in key_b1
    assert key_b1 != key_a1

    # 清空大宝会话后再提问 -> session_key 自动轮换为新会话
    del_resp = client.delete(f"/api/chat/history?babyId={baby_a_id}", headers=headers)
    assert del_resp.status_code == 200
    r4 = client.post("/api/chat/send", json={"content": "清空后第1问", "babyId": baby_a_id}, headers=headers)
    assert r4.status_code == 200
    key_a_new = sent_payloads[3]["session_key"]
    assert key_a_new.startswith(f"u{user_id}:b{baby_a_id}:s")
    assert key_a_new != key_a1
