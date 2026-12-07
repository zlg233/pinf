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
