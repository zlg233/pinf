"""本地 P1 审核台演示启动器（SQLite + 预置数据，仅本地，不用于生产）。"""
import hashlib
import os
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.normpath(os.path.join(HERE, "..", "backend"))
DEMO_DIR = os.path.join(tempfile.gettempdir(), "pinf-kb-demo")
STORAGE = os.path.join(DEMO_DIR, "kb-storage")
os.makedirs(STORAGE, exist_ok=True)
DB_PATH = os.path.join(DEMO_DIR, "demo.db")

os.environ["DATABASE_URL"] = "postgresql://127.0.0.1:5432/demo"
os.environ.setdefault("SECRET_KEY", "demo-secret")
os.environ.setdefault("JWT_SECRET_KEY", "demo-jwt-secret")
os.environ["KB_STORAGE_DIR"] = STORAGE
os.environ["WECHAT_SYNC_ENABLED"] = "false"
os.environ["NOTIFICATIONS_ENABLED"] = "false"
os.environ["RAG_ENABLED"] = "false"

sys.path.insert(0, BACKEND)

from config import Config


class DemoConfig(Config):
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + DB_PATH.replace(os.sep, "/")
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"check_same_thread": False}}
    RUN_MIGRATIONS = False
    KB_STORAGE_DIR = STORAGE
    KB_MAX_UPLOAD_BYTES = 30 * 1024 * 1024
    WECHAT_SYNC_ENABLED = False
    NOTIFICATIONS_ENABLED = False


from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models.user import User  # noqa: E402
from models.kb import KbChunk, KbDocument  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

app = create_app(DemoConfig)

MINIMAL_PDF = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 144]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length 58>>stream
BT /F1 12 Tf 20 100 Td (Demo PDF - vaccination guide) Tj ET
endstream
endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>
%%EOF
"""


def seed():
    with app.app_context():
        admin = User.query.filter_by(phone="13800138000").first()
        if admin is None:
            admin = User(
                phone="13800138000",
                name="演示管理员",
                role="admin",
                password_hash=generate_password_hash("Demo1234"),
            )
            db.session.add(admin)
            db.session.commit()

        if KbDocument.query.first() is None:
            sha = hashlib.sha256(MINIMAL_PDF).hexdigest()
            with open(os.path.join(STORAGE, sha + ".pdf"), "wb") as fh:
                fh.write(MINIMAL_PDF)
            doc = KbDocument(
                sha256=sha,
                title="演示：儿童疫苗接种指南",
                source_type="file",
                raw_path=sha + ".pdf",
                mime="application/pdf",
                pages=1,
                status="parsed",
                allow_third_party=False,
                created_at=datetime.utcnow(),
            )
            db.session.add(doc)
            db.session.commit()

            samples = [
                ("接种前应确认儿童近三天无发热、无急性疾病，并携带预防接种证。",
                 "pdf:1", "pass", "health", 0.95, "内容完整，可进入审核"),
                ("早产儿、免疫缺陷儿童需由儿科医生评估后再安排接种时间。",
                 "pdf:1", "pass", "health", 0.90, "内容完整，可进入审核"),
                ("本段用于演示驳回流程：内容重复且与主题无关，请填写理由后驳回。",
                 "pdf:1", "review", "other", 0.40, "疑似低质量片段，需人工判定"),
            ]
            for seq, (content, locator, verdict, cat, quality, reason) in enumerate(samples):
                chash = hashlib.sha256(content.encode("utf-8")).hexdigest()
                db.session.add(KbChunk(
                    id=chash,
                    document_id=doc.id,
                    seq=seq,
                    content=content,
                    content_hash=chash,
                    locator=locator,
                    screen_verdict=verdict,
                    screen_category=cat,
                    screen_quality=quality,
                    screen_reason=reason,
                    review_status="pending_review",
                ))
            db.session.commit()
            print(f"seeded admin=13800138000/Demo1234 doc={doc.id} chunks=3", flush=True)
        else:
            print("seed skipped: demo data already present", flush=True)


if __name__ == "__main__":
    seed()
    print("demo backend listening on http://127.0.0.1:18510", flush=True)
    app.run(host="127.0.0.1", port=18510, debug=False, use_reloader=False, threaded=True)
