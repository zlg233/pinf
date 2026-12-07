"""多格式上传校验、原件下载与失败重试接口测试。"""

import hashlib
import zipfile
from datetime import datetime, timezone
from io import BytesIO

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from models import db
from models.kb import KbDocument
from models.user import User

BASE = "/api/admin/kb"

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x00IEND\xaeB`\x82"
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP_BYTES = b"RIFF\x14\x00\x00\x00WEBPVP8 \x08\x00\x00\x00\x00\x00\x00\x00"


def _make_docx_bytes(include_document_xml=True):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        if include_document_xml:
            zf.writestr("word/document.xml", "<w:document></w:document>")
    return buf.getvalue()


DOCX_BYTES = _make_docx_bytes(True)
PLAIN_ZIP_BYTES = _make_docx_bytes(False)


@pytest.fixture
def kb_client(tmp_path):
    from routes.admin_kb import admin_kb_bp

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/test.db",
        JWT_SECRET_KEY="a" * 32,
        KB_STORAGE_DIR=tmp_path / "originals",
        KB_MAX_UPLOAD_BYTES=1024 * 64,
    )
    db.init_app(app)
    JWTManager(app)
    app.register_blueprint(admin_kb_bp, url_prefix=BASE)
    with app.app_context():
        db.create_all()
        users = [User(role="admin"), User(role="user")]
        db.session.add_all(users)
        db.session.commit()
        headers = [
            {"Authorization": "Bearer " + create_access_token(identity=str(u.id))}
            for u in users
        ]
    yield app, app.test_client(), headers
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.mark.parametrize(
    "filename,content,expected_ext,expected_mime",
    [
        ("scan.png", PNG_BYTES, ".png", "image/png"),
        ("photo.JPG", JPEG_BYTES, ".jpg", "image/jpeg"),
        ("photo.jpeg", JPEG_BYTES, ".jpeg", "image/jpeg"),
        ("card.webp", WEBP_BYTES, ".webp", "image/webp"),
        (
            "guide.docx",
            DOCX_BYTES,
            ".docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
    ],
)
def test_supported_multiformat_upload_and_source(
    kb_client, filename, content, expected_ext, expected_mime
):
    app, client, (admin, _) = kb_client
    resp = client.post(
        BASE + "/documents",
        headers=admin,
        data={
            "title": "育儿指南",
            "allow_third_party": "true",
            "file": (BytesIO(content), filename),
        },
    )
    assert resp.status_code == 201
    doc_id = resp.json["data"]["id"]

    detail = client.get(f"{BASE}/documents/{doc_id}", headers=admin).json["data"]
    assert detail["mime"] == expected_mime
    assert detail["allow_third_party"] is True

    with client.get(detail["source_url"], headers=admin) as source:
        assert source.status_code == 200
        assert source.mimetype == expected_mime
        assert source.data == content

    stored, = app.config["KB_STORAGE_DIR"].iterdir()
    assert stored.name == hashlib.sha256(content).hexdigest() + expected_ext


@pytest.mark.parametrize(
    "filename,content",
    [
        ("disguised.pdf", PNG_BYTES),
        ("disguised.png", JPEG_BYTES),
        ("truncated.jpg", b"\xff\xd8\xff\xe0truncated"),
        ("bad.webp", b"RIFF\x10\x00\x00\x00AVI "),
        ("plain-zip.docx", PLAIN_ZIP_BYTES),
        ("note.txt", b"hello world"),
        ("noext", PNG_BYTES),
    ],
)
def test_mismatched_or_unsupported_files_rejected_cleanly(kb_client, filename, content):
    app, client, (admin, _) = kb_client
    resp = client.post(
        BASE + "/documents",
        headers=admin,
        data={
            "title": "无效文件",
            "allow_third_party": "true",
            "file": (BytesIO(content), filename),
        },
    )
    assert resp.status_code == 415
    assert not list(app.config["KB_STORAGE_DIR"].glob("*"))
    assert client.get(BASE + "/documents", headers=admin).json["data"] == []


def test_retry_document_endpoint(kb_client):
    app, client, (admin, normal_user) = kb_client
    # 权限校验
    assert client.post(f"{BASE}/documents/1/retry").status_code == 401
    assert client.post(f"{BASE}/documents/1/retry", headers=normal_user).status_code == 403
    assert client.post(f"{BASE}/documents/999/retry", headers=admin).status_code == 404

    # 创建两篇文档：一篇允许第三方、一篇不允许
    doc_ok = client.post(
        BASE + "/documents",
        headers=admin,
        data={"title": "可重试", "allow_third_party": "true", "file": (BytesIO(PNG_BYTES), "a.png")},
    ).json["data"]["id"]
    doc_blocked = client.post(
        BASE + "/documents",
        headers=admin,
        data={"title": "禁止云端", "allow_third_party": "false", "file": (BytesIO(JPEG_BYTES), "b.jpg")},
    ).json["data"]["id"]

    # 非 failed 状态不能重试 -> 409
    assert client.post(f"{BASE}/documents/{doc_ok}/retry", headers=admin).status_code == 409

    with app.app_context():
        d1 = db.session.get(KbDocument, doc_ok)
        d1.status = "failed"
        d1.attempts = 3
        d1.failure_reason = "MinerU timeout"
        d1.next_run_at = datetime.now(timezone.utc)
        d2 = db.session.get(KbDocument, doc_blocked)
        d2.status = "failed"
        d2.failure_reason = "未勾选允许第三方解析"
        db.session.commit()

    # allow_third_party=False -> 400
    assert client.post(f"{BASE}/documents/{doc_blocked}/retry", headers=admin).status_code == 400

    # 正常重试 -> 200 且状态复位
    retried = client.post(f"{BASE}/documents/{doc_ok}/retry", headers=admin)
    assert retried.status_code == 200
    assert retried.json["data"]["status"] == "received"

    detail = client.get(f"{BASE}/documents/{doc_ok}", headers=admin).json["data"]
    assert detail["status"] == "received"
    assert detail["attempts"] == 0
    assert detail["failure_reason"] is None
    assert detail["next_run_at"] is None
