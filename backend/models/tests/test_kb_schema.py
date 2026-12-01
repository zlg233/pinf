import pytest
from datetime import date
from decimal import Decimal

from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from models import KbChunk, KbDocument, KbQuota, KbRelease, User, db


def test_kb_tables_and_release_invariants(app):
    with app.app_context():
        assert {"kb_documents", "kb_chunks", "kb_releases", "kb_quota"} <= set(
            inspect(db.engine).get_table_names()
        )
        user = User()
        document = KbDocument(sha256="a" * 64, title="PDF", source_type="file", raw_path="a.pdf")
        db.session.add_all([user, document])
        db.session.flush()
        assert document.id and document.to_dict()["status"] == "received"
        assert document.to_dict()["allowThirdParty"] is False
        for key in "abc":
            release = KbRelease(release_key=key * 64, chunk_ids=["a", "b"], released_by=user.id)
            db.session.add(release)
            db.session.flush()
            assert release.to_dict()["chunkCount"] == 2
        db.session.execute(text("UPDATE kb_releases SET is_active = true WHERE id = 1"))
        with pytest.raises(IntegrityError):
            db.session.execute(text("UPDATE kb_releases SET is_active = true WHERE id = 2"))


def test_chunk_and_quota_serialization(db_session):
    chunk = KbChunk(id="b" * 64, document_id=1, seq=0, content="正文", content_hash="c" * 64,
                    locator="page:1", screen_quality=Decimal("0.85"))
    quota = KbQuota(day=date(2026, 11, 27), cost_estimate=Decimal("123.456789"))
    db_session.add_all([KbDocument(id=1, sha256="a" * 64, title="PDF", raw_path="a.pdf", source_type="file"), quota])
    db_session.flush()
    db_session.add(chunk)
    db_session.flush()
    assert chunk.to_dict()["reviewStatus"] == "pending_screen"
    assert chunk.to_dict()["screenQuality"] == "0.85"
    assert quota.to_dict() == {
        "day": "2026-11-27", "mineruPages": 0, "llmCalls": 0, "costEstimate": "123.456789",
    }


@pytest.mark.parametrize("sha,title", [("z" * 64, "ok"), ("a" * 63, "ok"), ("b" * 64, " ")])
def test_document_rejects_invalid_source_metadata(db_session, sha, title):
    db_session.add(KbDocument(sha256=sha, title=title, source_type="file", raw_path="a.pdf"))
    with pytest.raises(IntegrityError):
        db_session.flush()
