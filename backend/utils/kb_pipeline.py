"""知识库后台解析与初筛流水线（①轮询 → ②MinerU解析 → ③分块 → ④AI初筛）。"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import logging
from pathlib import Path

from flask import current_app
from sqlalchemy import and_, func, or_

from models import db
from models.kb import KbChunk, KbDocument, KbQuota
from utils.kb_chunking import build_chunks_from_mineru
from utils.kb_formats import is_valid_raw_path
from utils.kb_mineru import MinerUClient, MinerUError
from utils.kb_screening import screen_chunk

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
ESTIMATED_COST_PER_LLM_CALL = Decimal("0.002000")


def _utcnow():
    return datetime.now(timezone.utc)


def _is_due(next_run_at, now):
    if next_run_at is None:
        return True
    if next_run_at.tzinfo is None:
        return next_run_at <= now.replace(tzinfo=None)
    return next_run_at <= now


def _quota_allows_run(today, daily_page_limit, monthly_cost_limit):
    quota = db.session.get(KbQuota, today)
    if quota and quota.mineru_pages >= daily_page_limit:
        logger.warning("今日 MinerU 页数已达上限（%s/%s），暂停拉取新任务", quota.mineru_pages, daily_page_limit)
        return False

    month_start = today.replace(day=1)
    monthly_cost = (
        db.session.query(func.coalesce(func.sum(KbQuota.cost_estimate), 0))
        .filter(KbQuota.day >= month_start)
        .scalar()
    )
    if Decimal(str(monthly_cost or 0)) >= Decimal(str(monthly_cost_limit)):
        logger.warning("本月 AI 初筛费用已达上限（%s/%s），暂停拉取新任务", monthly_cost, monthly_cost_limit)
        return False
    return True


def _record_quota(today, pages=0, llm_calls=0, cost=Decimal("0")):
    if pages <= 0 and llm_calls <= 0 and cost <= 0:
        return
    quota = db.session.get(KbQuota, today)
    if quota is None:
        quota = KbQuota(
            day=today,
            mineru_pages=0,
            llm_calls=0,
            cost_estimate=Decimal("0"),
        )
        db.session.add(quota)
    quota.mineru_pages = (quota.mineru_pages or 0) + int(pages)
    quota.llm_calls = (quota.llm_calls or 0) + int(llm_calls)
    quota.cost_estimate = Decimal(str(quota.cost_estimate or 0)) + Decimal(str(cost))


def _claim_next_document(now):
    query = (
        KbDocument.query.filter(
            or_(
                KbDocument.status == "received",
                and_(
                    KbDocument.status == "failed",
                    KbDocument.attempts < MAX_ATTEMPTS,
                    KbDocument.next_run_at.isnot(None),
                ),
            )
        )
        .order_by(KbDocument.created_at.asc(), KbDocument.id.asc())
    )
    if db.engine.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)

    for candidate in query.limit(10).all():
        if _is_due(candidate.next_run_at, now):
            return candidate
    return None


def _default_mineru_client():
    cfg = current_app.config
    return MinerUClient(
        token=cfg.get("MINERU_TOKEN", ""),
        api_base=cfg.get("MINERU_API_BASE", "https://mineru.net"),
        model_version=cfg.get("MINERU_MODEL_VERSION", "vlm"),
        poll_interval=cfg.get("MINERU_POLL_INTERVAL_SECONDS", 5),
        poll_timeout=cfg.get("MINERU_POLL_TIMEOUT_SECONDS", 600),
    )


def _default_screener(**kwargs):
    cfg = current_app.config
    auth = (cfg.get("N8N_BASIC_AUTH_USER", ""), cfg.get("N8N_BASIC_AUTH_PASSWORD", ""))
    return screen_chunk(
        chunk_id=kwargs["chunk_id"],
        document_title=kwargs["document_title"],
        content=kwargs["content"],
        locator=kwargs["locator"],
        webhook_url=cfg.get("KB_SCREEN_WEBHOOK_URL", ""),
        auth=auth,
        timeout=cfg.get("KB_SCREEN_TIMEOUT_SECONDS", 8),
        retries=2,
    )


def _mark_failed(doc, reason, retryable=True):
    doc.status = "failed"
    doc.failure_reason = str(reason)[:500]
    if not retryable:
        doc.next_run_at = None
    else:
        doc.attempts = (doc.attempts or 0) + 1
        if doc.attempts < MAX_ATTEMPTS:
            backoff_minutes = min(2 ** doc.attempts, 60)
            doc.next_run_at = _utcnow() + timedelta(minutes=backoff_minutes)
        else:
            doc.next_run_at = None
    db.session.commit()


def process_document(doc, mineru_client=None, screener=None):
    """处理单个候选文档：校验授权 → MinerU解析 → 分块入库 → AI初筛。"""
    if not doc.allow_third_party:
        _mark_failed(
            doc,
            "未勾选允许第三方云端解析，当前版本暂不支持本地解析",
            retryable=False,
        )
        return doc.id

    storage_dir = Path(current_app.config["KB_STORAGE_DIR"]).resolve()
    if not is_valid_raw_path(doc.raw_path, doc.sha256):
        _mark_failed(doc, "原件路径校验失败", retryable=False)
        return doc.id

    raw_file = storage_dir / doc.raw_path
    if not raw_file.is_file():
        _mark_failed(doc, "原件文件在磁盘上不存在", retryable=False)
        return doc.id

    doc.status = "parsing"
    doc.failure_reason = None
    db.session.commit()

    client = mineru_client or _default_mineru_client()
    screen_fn = screener or _default_screener
    parsed_dir = storage_dir / "parsed" / doc.sha256

    try:
        result = client.parse_file(raw_file, output_dir=parsed_dir, data_id=str(doc.id))
    except MinerUError as exc:
        logger.warning("文档 #%s MinerU 解析失败: %s", doc.id, exc)
        _mark_failed(doc, str(exc), retryable=True)
        return doc.id
    except Exception as exc:  # noqa: BLE001 - 兜底记录失败，防止 worker 崩溃
        logger.exception("文档 #%s 解析出现未预期异常", doc.id)
        _mark_failed(doc, f"解析异常: {exc}", retryable=True)
        return doc.id

    max_chars = int(current_app.config.get("KB_CHUNK_MAX_CHARS", 380))
    chunk_items = build_chunks_from_mineru(
        doc_sha256=doc.sha256,
        mime=doc.mime,
        content_list=result.content_list,
        markdown=result.markdown,
        max_chars=max_chars,
    )
    if not chunk_items:
        _mark_failed(doc, "MinerU 解析未提取到有效文本内容", retryable=False)
        return doc.id

    doc.pages = max(1, int(result.page_count or 1))
    doc.parse_engine = "mineru"
    doc.status = "parsed"
    _record_quota(date.today(), pages=doc.pages)

    existing_ids = {
        row[0]
        for row in db.session.query(KbChunk.id).filter_by(document_id=doc.id).all()
    }
    for item in chunk_items:
        if item["id"] in existing_ids:
            continue
        db.session.add(
            KbChunk(
                id=item["id"],
                document_id=doc.id,
                seq=item["seq"],
                content=item["content"],
                content_hash=item["content_hash"],
                locator=item["locator"],
                review_status="pending_screen",
            )
        )
    db.session.commit()

    # 进入 AI 初筛：只写建议字段并推进到 pending_review，绝不绕过人工审核锁
    doc.status = "screening"
    db.session.commit()

    pending_chunks = (
        KbChunk.query.filter_by(document_id=doc.id, review_status="pending_screen")
        .order_by(KbChunk.seq.asc())
        .all()
    )
    llm_calls = 0
    for chunk in pending_chunks:
        decision = screen_fn(
            chunk_id=chunk.id,
            document_title=doc.title,
            content=chunk.content,
            locator=chunk.locator,
        )
        chunk.screen_verdict = decision.verdict
        chunk.screen_category = decision.category
        chunk.screen_quality = decision.quality
        chunk.screen_reason = decision.reason
        chunk.review_status = "pending_review"
        if decision.used_llm:
            llm_calls += 1

    if llm_calls:
        _record_quota(
            date.today(),
            llm_calls=llm_calls,
            cost=ESTIMATED_COST_PER_LLM_CALL * llm_calls,
        )

    doc.status = "pending_review"
    doc.next_run_at = None
    doc.failure_reason = None
    db.session.commit()
    logger.info(
        "文档 #%s 解析与初筛完成：页数=%s，新增/待审片段=%s，LLM调用=%s",
        doc.id,
        doc.pages,
        len(pending_chunks),
        llm_calls,
    )
    return doc.id


def process_next_document(mineru_client=None, screener=None):
    """轮询并处理一条待解析文档，返回处理的 doc_id 或 None。"""
    cfg = current_app.config
    daily_limit = int(cfg.get("KB_DAILY_PAGE_LIMIT", 500))
    monthly_limit = float(cfg.get("KB_MONTHLY_COST_LIMIT", 20.0))
    if not _quota_allows_run(date.today(), daily_limit, monthly_limit):
        return None

    doc = _claim_next_document(_utcnow())
    if doc is None:
        return None
    return process_document(doc, mineru_client=mineru_client, screener=screener)
