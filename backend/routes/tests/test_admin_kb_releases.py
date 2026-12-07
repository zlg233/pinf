"""知识库一键发布、幂等性、版本回滚与检索缓存刷新测试。"""

from datetime import datetime, timezone
import hashlib

import numpy as np
import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from models import db
from models.kb import KbChunk, KbDocument, KbRelease
from models.rag_chunk import RagChunk
from models.user import User
from utils.rag import ApprovedChunkStore, DIMENSION

BASE = "/api/admin/kb"


class FakePassageEmbedder:
    """确定性 384 维向量编码器，用于离线验证发布、检索与回滚。"""

    model_id = "fake-minilm@v1"

    def encode_passage(self, text):
        vec = np.zeros(DIMENSION, dtype=np.float32)
        idx = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16) % DIMENSION
        vec[idx] = 1.0
        return vec


def _chunk_id(label):
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


@pytest.fixture
def release_env(tmp_path, monkeypatch):
    from routes.admin_kb import admin_kb_bp
    from utils import kb_release

    monkeypatch.setattr(kb_release, "_default_embedder", lambda: FakePassageEmbedder())

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/release.db",
        JWT_SECRET_KEY="a" * 32,
        KB_STORAGE_DIR=str(tmp_path / "originals"),
        KB_MAX_UPLOAD_BYTES=1024 * 64,
    )
    db.init_app(app)
    JWTManager(app)
    app.register_blueprint(admin_kb_bp, url_prefix=BASE)
    with app.app_context():
        db.create_all()
        admin = User(role="admin", name="张医生")
        normal = User(role="user", name="普通用户")
        db.session.add_all([admin, normal])
        db.session.commit()
        headers = [
            {"Authorization": "Bearer " + create_access_token(identity=str(u.id))}
            for u in (admin, normal)
        ]
        doc = KbDocument(
            sha256=_chunk_id("doc-1"),
            title="早产儿护理指南",
            source_type="file",
            raw_path=_chunk_id("doc-1") + ".pdf",
            mime="application/pdf",
            status="pending_review",
            allow_third_party=True,
        )
        db.session.add(doc)
        db.session.commit()
        doc_id = doc.id
        admin_id = admin.id
    yield app, app.test_client(), headers, doc_id, admin_id
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _add_chunk(doc_id, seq, content, status, admin_id, locator="pdf:5"):
    cid = _chunk_id(f"{doc_id}:{seq}:{content}")
    now = datetime.now(timezone.utc) if status in ("approved", "rejected") else None
    chunk = KbChunk(
        id=cid,
        document_id=doc_id,
        seq=seq,
        content=content,
        content_hash=_chunk_id(content),
        locator=locator,
        review_status=status,
        reviewed_by=admin_id if now else None,
        reviewed_at=now,
    )
    db.session.add(chunk)
    db.session.commit()
    return cid


def test_release_endpoints_require_admin(release_env):
    _, client, (_, normal), _, _ = release_env
    for method, path in [
        ("get", "/releases"),
        ("post", "/releases"),
        ("post", "/releases/1/rollback"),
    ]:
        fn = getattr(client, method)
        assert fn(BASE + path).status_code == 401
        assert fn(BASE + path, headers=normal).status_code == 403


def test_publish_rejects_when_no_approved_chunks(release_env):
    app, client, (admin, _), doc_id, admin_id = release_env
    with app.app_context():
        _add_chunk(doc_id, 0, "待审内容不应上线", "pending_review", admin_id)
        _add_chunk(doc_id, 1, "已驳回内容不应上线", "rejected", admin_id)

    resp = client.post(BASE + "/releases", headers=admin, json={"note": "首次发布"})
    assert resp.status_code == 400


def test_publish_only_approved_is_idempotent_and_populates_rag_chunks(release_env):
    app, client, (admin, _), doc_id, admin_id = release_env
    with app.app_context():
        approved_id = _add_chunk(doc_id, 0, "早产儿出院后一至两周内首次随访。", "approved", admin_id, locator="pdf:12")
        _add_chunk(doc_id, 1, "待审片段不能进入检索库。", "pending_review", admin_id, locator="pdf:13")
        _add_chunk(doc_id, 2, "驳回片段不能进入检索库。", "rejected", admin_id, locator="pdf:14")

    first = client.post(BASE + "/releases", headers=admin, json={"note": "v1 发布"})
    assert first.status_code == 201
    rel_v1 = first.json["data"]
    assert rel_v1["is_active"] is True
    assert rel_v1["chunk_count"] == 1
    assert rel_v1["note"] == "v1 发布"

    # 幂等：相同已批准集合重复发布，返回同一 release，不新建重复版本
    second = client.post(BASE + "/releases", headers=admin, json={"note": "重复点击"})
    assert second.status_code == 200
    assert second.json["data"]["id"] == rel_v1["id"]

    with app.app_context():
        live_rows = RagChunk.query.all()
        assert [r.id for r in live_rows] == [approved_id]
        assert live_rows[0].meta["title"] == "早产儿护理指南"
        assert live_rows[0].meta["locator"] == "pdf:12"
        assert live_rows[0].meta["pdf_page"] == 12
        assert live_rows[0].model_id == "fake-minilm@v1"
        assert len(live_rows[0].embedding) == DIMENSION * 4
        assert db.session.get(KbDocument, doc_id).status == "published"


def test_same_count_replacement_and_rollback_refresh_chunk_store_cache(release_env):
    """验收核心：同数量版本替换与回滚后，ApprovedChunkStore 缓存立即失效，撤下内容不再命中。"""
    app, client, (admin, _), doc_id, admin_id = release_env
    store = ApprovedChunkStore()

    with app.app_context():
        c1 = _add_chunk(doc_id, 0, "版本一：旧喂养指南内容。", "approved", admin_id, locator="pdf:1")

    r1 = client.post(BASE + "/releases", headers=admin, json={"note": "v1"}).json["data"]
    with app.app_context():
        _, rows_v1 = store.load()
        assert [r["id"] for r in rows_v1] == [c1]

    # 新增 c2 并批准，同时发布 v2（2 条）
    with app.app_context():
        c2 = _add_chunk(doc_id, 1, "版本二：新随访建议内容。", "approved", admin_id, locator="pdf:2")
    r2 = client.post(BASE + "/releases", headers=admin, json={"note": "v2"}).json["data"]
    assert r2["id"] != r1["id"] and r2["is_active"] is True

    with app.app_context():
        _, rows_v2 = store.load()
        assert {r["id"] for r in rows_v2} == {c1, c2}
        # 确认只有一条 is_active
        assert KbRelease.query.filter_by(is_active=True).count() == 1

    # 回滚到 v1：c2 必须从 rag_chunks 撤下，且同一 store 实例缓存能感知并重载
    rb = client.post(f"{BASE}/releases/{r1['id']}/rollback", headers=admin)
    assert rb.status_code == 200
    assert rb.json["data"]["id"] == r1["id"]
    assert rb.json["data"]["is_active"] is True

    with app.app_context():
        _, rows_after_rb = store.load()
        assert [r["id"] for r in rows_after_rb] == [c1]
        assert KbRelease.query.filter_by(is_active=True).count() == 1

    # 列表接口准确反映当前状态与未发布变更标记
    listing = client.get(BASE + "/releases", headers=admin).json["data"]
    assert listing["active_release_id"] == r1["id"]
    assert listing["approved_count"] == 2
    assert listing["has_unpublished_changes"] is True
    assert len(listing["releases"]) == 2


def _seed_legacy_rag_chunk(legacy_id, content="存量历史知识"):
    from datetime import date

    vec = np.zeros(DIMENSION, dtype=np.float32)
    vec[0] = 1.0
    db.session.add(
        RagChunk(
            id=legacy_id,
            content=content,
            embedding=vec.tobytes(),
            meta={"title": "历史指南", "locator": "legacy:1"},
            model_id="legacy-model",
            review_status="approved",
            reviewed_by="历史导入",
            reviewed_at=date(2026, 1, 1),
        )
    )
    db.session.commit()


def test_default_merge_mode_preserves_legacy_chunks_and_rolls_back_safely(release_env):
    app, client, (admin, _), doc_id, admin_id = release_env
    with app.app_context():
        _seed_legacy_rag_chunk("legacy-1", "历史知识一")
        _seed_legacy_rag_chunk("legacy-2", "历史知识二")
        c1 = _add_chunk(doc_id, 0, "新审核知识一", "approved", admin_id, locator="pdf:1")

    # 默认即 merge 模式：保留历史存量 + 合并新批准片段
    r1_resp = client.post(BASE + "/releases", headers=admin, json={"note": "增量 v1"})
    assert r1_resp.status_code == 201
    r1 = r1_resp.json["data"]

    with app.app_context():
        ids_v1 = {row.id for row in RagChunk.query.all()}
        assert ids_v1 == {"legacy-1", "legacy-2", c1}

    overview = client.get(BASE + "/releases", headers=admin).json["data"]
    assert overview["legacy_count"] == 2
    assert overview["live_count"] == 3

    # 再批准 c2 并增量发布 v2
    with app.app_context():
        c2 = _add_chunk(doc_id, 1, "新审核知识二", "approved", admin_id, locator="pdf:2")
    r2_resp = client.post(BASE + "/releases", headers=admin, json={"note": "增量 v2", "mode": "merge"})
    assert r2_resp.status_code == 201

    with app.app_context():
        assert {row.id for row in RagChunk.query.all()} == {"legacy-1", "legacy-2", c1, c2}

    # 回滚到 v1：撤下 c2，但历史存量 legacy-1 / legacy-2 必须完好保留
    rb_resp = client.post(f"{BASE}/releases/{r1['id']}/rollback", headers=admin)
    assert rb_resp.status_code == 200
    with app.app_context():
        assert {row.id for row in RagChunk.query.all()} == {"legacy-1", "legacy-2", c1}


def test_replace_mode_clears_legacy_chunks_and_invalid_mode_returns_400(release_env):
    app, client, (admin, _), doc_id, admin_id = release_env
    with app.app_context():
        _seed_legacy_rag_chunk("legacy-old", "将被整包替换掉的旧知识")
        c1 = _add_chunk(doc_id, 0, "新版知识一", "approved", admin_id, locator="pdf:3")

    assert (
        client.post(BASE + "/releases", headers=admin, json={"mode": "unknown"}).status_code
        == 400
    )

    # 先 merge 保留存量
    first = client.post(BASE + "/releases", headers=admin, json={"mode": "merge"})
    assert first.status_code == 201
    with app.app_context():
        assert {row.id for row in RagChunk.query.all()} == {"legacy-old", c1}

    # 再显式 replace：即使片段集合相同，也应清掉存量，仅保留本次已批准片段
    second = client.post(BASE + "/releases", headers=admin, json={"mode": "replace"})
    assert second.status_code == 200
    with app.app_context():
        assert {row.id for row in RagChunk.query.all()} == {c1}

