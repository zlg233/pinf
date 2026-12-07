"""AI 初筛与知识库解析流水线（①轮询→②MinerU解析→③分块→④AI初筛）测试。"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib

import pytest
from flask import Flask

from models import db
from models.kb import KbChunk, KbDocument, KbQuota
from utils.kb_mineru import MinerUError, MinerUResult
from utils.kb_pipeline import process_next_document
from utils.kb_screening import ScreenDecision, screen_chunk


@pytest.fixture
def pipeline_app(tmp_path):
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path}/kb.db",
        KB_STORAGE_DIR=str(tmp_path / "storage"),
        MINERU_TOKEN="test-mineru-token",
        KB_DAILY_PAGE_LIMIT=500,
        KB_MONTHLY_COST_LIMIT=20.0,
        KB_CHUNK_MAX_CHARS=380,
        KB_SCREEN_WEBHOOK_URL="",
        KB_SCREEN_TIMEOUT_SECONDS=8,
    )
    (tmp_path / "storage").mkdir(parents=True, exist_ok=True)
    db.init_app(app)
    with app.app_context():
        db.create_all()
    yield app, tmp_path / "storage"
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _seed_doc(storage, content=b"%PDF-1.4\n%%EOF\n", ext=".pdf", mime="application/pdf", allow_third_party=True):
    sha = hashlib.sha256(content).hexdigest()
    raw_name = f"{sha}{ext}"
    (storage / raw_name).write_bytes(content)
    doc = KbDocument(
        sha256=sha,
        title="早产儿护理手册",
        source_type="file",
        raw_path=raw_name,
        mime=mime,
        status="received",
        allow_third_party=allow_third_party,
    )
    db.session.add(doc)
    db.session.commit()
    return doc.id


class FakeMinerU:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def parse_file(self, file_path, output_dir, data_id=""):
        self.calls.append((str(file_path), str(output_dir), data_id))
        if self.error:
            raise self.error
        return self.result


def test_screen_chunk_deterministic_skips_noise_without_http():
    called = {"n": 0}

    def boom(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("should not call webhook for noise")

    short = screen_chunk(
        chunk_id="a" * 64,
        document_title="手册",
        content="太短了",
        locator="pdf:1",
        webhook_url="https://flows.example/webhook/kb-screen",
        post_fn=boom,
    )
    toc = screen_chunk(
        chunk_id="b" * 64,
        document_title="手册",
        content="目录\n第一章 喂养............ 1\n第二章 护理............ 12\n第三章 随访............ 28",
        locator="pdf:2",
        webhook_url="https://flows.example/webhook/kb-screen",
        post_fn=boom,
    )
    assert called["n"] == 0
    assert short.verdict == "reject" and short.used_llm is False
    assert toc.verdict == "reject" and toc.used_llm is False


def test_screen_chunk_calls_webhook_and_normalizes_response():
    class Resp:
        status_code = 200

        def json(self):
            return {
                "verdict": "keep",
                "category": "feeding",
                "quality": 0.92,
                "reason": "核心早产儿喂养建议，表述完整",
            }

    decision = screen_chunk(
        chunk_id="c" * 64,
        document_title="喂养手册",
        content="早产儿出院后若母乳喂养，应根据医生评估决定是否继续添加母乳强化剂，并定期复查体重与身长增长曲线。",
        locator="pdf:5",
        webhook_url="https://flows.example/webhook/kb-screen",
        auth=("u", "p"),
        post_fn=lambda url, **kw: Resp(),
    )
    assert decision.verdict == "accept"
    assert decision.category == "feeding"
    assert decision.quality == Decimal("0.92")
    assert decision.used_llm is True


def test_screen_chunk_gracefully_falls_back_on_error():
    def fail(*args, **kwargs):
        raise RuntimeError("timeout")

    decision = screen_chunk(
        chunk_id="d" * 64,
        document_title="喂养手册",
        content="早产儿出院后若母乳喂养，应根据医生评估决定是否继续添加母乳强化剂，并定期复查体重与身长增长曲线。",
        locator="pdf:5",
        webhook_url="https://flows.example/webhook/kb-screen",
        retries=1,
        post_fn=fail,
    )
    assert decision.verdict is None
    assert decision.used_llm is False
    assert "人工" in decision.reason


def test_pipeline_happy_path_keeps_human_review_safety_lock(pipeline_app):
    app, storage = pipeline_app
    with app.app_context():
        doc_id = _seed_doc(storage)
        mineru = FakeMinerU(
            result=MinerUResult(
                markdown="# 第一章\n\n内容",
                content_list=[
                    {"type": "text", "text": "第一章 随访", "text_level": 1, "page_idx": 0},
                    {
                        "type": "text",
                        "text": "早产儿出院后应在一至两周内前往新生儿随访门诊复查，由医生评估体重增长、喂养情况及神经发育表现。",
                        "page_idx": 0,
                    },
                    {"type": "text", "text": "版权所有 ISBN 978-7-117-00000-0", "page_idx": 1},
                ],
                page_count=2,
            )
        )

        def fake_screener(**kwargs):
            if "ISBN" in kwargs["content"]:
                return ScreenDecision("reject", "noise", Decimal("0.1"), "版权信息", False)
            return ScreenDecision("accept", "follow_up", Decimal("0.95"), "核心随访规范", True)

        processed = process_next_document(mineru_client=mineru, screener=fake_screener)
        assert processed == doc_id

        doc = db.session.get(KbDocument, doc_id)
        assert doc.status == "pending_review"
        assert doc.parse_engine == "mineru"
        assert doc.pages == 2
        assert doc.failure_reason is None

        chunks = KbChunk.query.filter_by(document_id=doc_id).order_by(KbChunk.seq).all()
        assert len(chunks) == 2
        # 安全锁验证：AI 初筛绝不直接写 approved 或 rejected，全部进入 pending_review 等待人工确认
        for ch in chunks:
            assert ch.review_status == "pending_review"
            assert ch.reviewed_by is None
            assert ch.reviewed_at is None
        assert chunks[0].screen_verdict == "accept"
        assert chunks[0].locator == "pdf:1"
        assert chunks[1].screen_verdict == "reject"
        assert chunks[1].locator == "pdf:2"

        quota = db.session.get(KbQuota, date.today())
        assert quota is not None
        assert quota.mineru_pages == 2
        assert quota.llm_calls == 1
        assert quota.cost_estimate > 0


def test_pipeline_blocks_document_without_third_party_consent(pipeline_app):
    app, storage = pipeline_app
    with app.app_context():
        doc_id = _seed_doc(storage, allow_third_party=False)
        mineru = FakeMinerU()

        processed = process_next_document(mineru_client=mineru)
        assert processed == doc_id
        assert mineru.calls == []

        doc = db.session.get(KbDocument, doc_id)
        assert doc.status == "failed"
        assert doc.next_run_at is None
        assert "第三方" in (doc.failure_reason or "")


def test_pipeline_retries_with_backoff_and_stops_after_max_attempts(pipeline_app):
    app, storage = pipeline_app
    with app.app_context():
        doc_id = _seed_doc(storage)
        mineru = FakeMinerU(error=MinerUError("服务繁忙"))

        # 第 1 次失败：attempts=1，设置退避重试时间
        assert process_next_document(mineru_client=mineru) == doc_id
        doc = db.session.get(KbDocument, doc_id)
        assert doc.status == "failed"
        assert doc.attempts == 1
        assert doc.next_run_at is not None

        # 未到退避时间不会被重复拉起
        assert process_next_document(mineru_client=mineru) is None

        # 模拟到期后再失败 2 次，达到上限 3 次后不再自动重试
        for expected_attempts in (2, 3):
            doc.next_run_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.session.commit()
            assert process_next_document(mineru_client=mineru) == doc_id
            doc = db.session.get(KbDocument, doc_id)
            assert doc.attempts == expected_attempts

        assert doc.next_run_at is None
        assert process_next_document(mineru_client=mineru) is None


def test_pipeline_respects_daily_page_quota(pipeline_app):
    app, storage = pipeline_app
    with app.app_context():
        doc_id = _seed_doc(storage)
        db.session.add(KbQuota(day=date.today(), mineru_pages=500, llm_calls=0, cost_estimate=Decimal("0")))
        db.session.commit()
        mineru = FakeMinerU()

        assert process_next_document(mineru_client=mineru) is None
        assert mineru.calls == []
        assert db.session.get(KbDocument, doc_id).status == "received"
