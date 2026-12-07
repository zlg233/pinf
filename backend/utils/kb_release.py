"""知识库版本发布与回滚（⑥ 发布：kb_chunks[approved] → 384 维向量 → rag_chunks）。"""

from datetime import date, datetime, timezone
import hashlib
import json
import re

from flask import current_app

from models import db
from models.kb import KbChunk, KbDocument, KbRelease
from models.rag_chunk import RagChunk
from models.user import User
from utils.rag import EXTENSION_KEY, EmbeddingUnavailable, QueryEmbedder

_PDF_PAGE_RE = re.compile(r"^pdf:([1-9]\d*)(?::|$)", re.IGNORECASE)
RELEASE_MODES = ("merge", "replace")


class ReleaseError(RuntimeError):
    """发布/回滚业务错误基类。"""

    status_code = 400


class ReleaseEmptyError(ReleaseError):
    status_code = 400


class ReleaseNotFoundError(ReleaseError):
    status_code = 404


class EmbedderUnavailableError(ReleaseError):
    status_code = 503


def compute_release_key(chunk_ids):
    """按排序后的片段 ID 列表生成 64 位小写 hex 幂等指纹。"""
    normalized = sorted(str(cid) for cid in chunk_ids)
    payload = json.dumps(normalized, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _parse_pdf_page(locator):
    match = _PDF_PAGE_RE.match(locator or "")
    return int(match.group(1)) if match else None


def _default_embedder():
    embedder = QueryEmbedder(current_app.config.get("RAG_MODEL_DIR"))
    if not embedder.available():
        raise EmbedderUnavailableError("向量模型不可用，请检查 RAG_MODEL_DIR 配置")
    return embedder


def _invalidate_rag_cache():
    rag_service = current_app.extensions.get(EXTENSION_KEY)
    if rag_service is not None and hasattr(rag_service, "store"):
        rag_service.store.invalidate()


def _serialize_release(release):
    return {
        "id": release.id,
        "release_key": release.release_key,
        "chunk_count": release.chunk_count if release.chunk_count is not None else len(release.chunk_ids or []),
        "released_by": release.released_by,
        "released_at": release.released_at.isoformat() if release.released_at else None,
        "is_active": bool(release.is_active),
        "note": release.note,
    }


def _build_rag_payloads(chunks, embedder):
    doc_ids = {c.document_id for c in chunks}
    docs = {
        d.id: d
        for d in KbDocument.query.filter(KbDocument.id.in_(doc_ids)).all()
    } if doc_ids else {}

    reviewer_ids = {c.reviewed_by for c in chunks if c.reviewed_by is not None}
    reviewers = {
        u.id: (u.name or u.phone or f"admin:{u.id}")
        for u in User.query.filter(User.id.in_(reviewer_ids)).all()
    } if reviewer_ids else {}

    now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
    records = []
    for chunk in chunks:
        try:
            vec = embedder.encode_passage(chunk.content)
        except EmbeddingUnavailable as exc:
            raise EmbedderUnavailableError(f"向量计算失败: {exc}") from exc
        doc = docs.get(chunk.document_id)
        pdf_page = _parse_pdf_page(chunk.locator)
        reviewed_date = (
            chunk.reviewed_at.date()
            if chunk.reviewed_at is not None
            else date.today()
        )
        records.append(
            {
                "id": chunk.id,
                "content": chunk.content,
                "embedding": vec.tobytes(),
                "meta": {
                    "title": doc.title if doc else "未命名资料",
                    "locator": chunk.locator,
                    "pdf_page": pdf_page,
                    "document_id": chunk.document_id,
                    "document_sha256": doc.sha256 if doc else None,
                    "kb_managed": True,
                },
                "model_id": getattr(embedder, "model_id", None) or "local-minilm",
                "review_status": "approved",
                "reviewed_by": reviewers.get(chunk.reviewed_by, f"admin:{chunk.reviewed_by}"),
                "reviewed_at": reviewed_date,
                "imported_at": now_dt,
            }
        )
    return records


def _validate_mode(mode):
    value = (mode or "merge").strip().lower() if isinstance(mode, str) else ""
    if value not in RELEASE_MODES:
        raise ReleaseError("发布模式必须为 merge（保留存量增量合并）或 replace（整包替换）")
    return value


def _is_kb_managed(row, known_kb_ids):
    meta = row.meta or {}
    return bool(meta.get("kb_managed")) or meta.get("document_id") is not None or row.id in known_kb_ids


def _known_kb_chunk_ids():
    return {row[0] for row in db.session.query(KbChunk.id).all()}


def _sync_rag_chunks(records, mode="merge"):
    target_ids = {r["id"] for r in records}
    existing = {row.id: row for row in RagChunk.query.all()}
    known_kb_ids = _known_kb_chunk_ids() if mode == "merge" else set()

    for old_id, row in existing.items():
        if old_id in target_ids:
            continue
        if mode == "replace" or _is_kb_managed(row, known_kb_ids):
            db.session.delete(row)

    for rec in records:
        row = existing.get(rec["id"])
        if row is None:
            db.session.add(RagChunk(**rec))
        else:
            row.content = rec["content"]
            row.embedding = rec["embedding"]
            row.meta = rec["meta"]
            row.model_id = rec["model_id"]
            row.review_status = "approved"
            row.reviewed_by = rec["reviewed_by"]
            row.reviewed_at = rec["reviewed_at"]
            row.imported_at = rec["imported_at"]


def _activate_release(target_release):
    KbRelease.query.filter(KbRelease.is_active.is_(True)).update(
        {"is_active": False}, synchronize_session=False
    )
    db.session.flush()
    target_release.is_active = True


def publish_release(user_id, note="", mode="merge", embedder=None):
    """将当前所有 approved 候选片段原子发布到 rag_chunks；默认保留历史存量增量合并。"""
    resolved_mode = _validate_mode(mode)
    chunks = (
        KbChunk.query.filter_by(review_status="approved")
        .order_by(KbChunk.id.asc())
        .all()
    )
    if not chunks:
        raise ReleaseEmptyError("当前没有已批准的片段可供发布")

    chunk_ids = [c.id for c in chunks]
    release_key = compute_release_key(chunk_ids)

    existing = KbRelease.query.filter_by(release_key=release_key).one_or_none()
    if existing is not None and existing.is_active and resolved_mode == "merge":
        return _serialize_release(existing), False

    emb = embedder or _default_embedder()
    records = _build_rag_payloads(chunks, emb)

    if existing is not None:
        if not existing.is_active:
            _activate_release(existing)
        release = existing
        created = False
    else:
        KbRelease.query.filter(KbRelease.is_active.is_(True)).update(
            {"is_active": False}, synchronize_session=False
        )
        db.session.flush()
        release = KbRelease(
            release_key=release_key,
            chunk_ids=chunk_ids,
            released_by=user_id,
            is_active=True,
            note=(note or "").strip() or None,
        )
        db.session.add(release)
        created = True

    _sync_rag_chunks(records, mode=resolved_mode)

    doc_ids = {c.document_id for c in chunks}
    if doc_ids:
        KbDocument.query.filter(
            KbDocument.id.in_(doc_ids),
            KbDocument.status.in_(("pending_review", "published")),
        ).update({"status": "published"}, synchronize_session=False)

    db.session.commit()
    db.session.refresh(release)
    _invalidate_rag_cache()
    return _serialize_release(release), created


def rollback_release(release_id, user_id, mode="merge", embedder=None):
    """回滚到指定历史发布版本，并同步替换 KB 片段（默认保留历史存量）。"""
    resolved_mode = _validate_mode(mode)
    target = db.session.get(KbRelease, release_id)
    if target is None:
        raise ReleaseNotFoundError("目标发布版本不存在")

    if target.is_active and resolved_mode == "merge":
        return _serialize_release(target)

    target_ids = list(target.chunk_ids or [])
    if not target_ids:
        raise ReleaseEmptyError("该历史版本不包含有效片段，无法回滚")

    chunks = (
        KbChunk.query.filter(
            KbChunk.id.in_(target_ids),
            KbChunk.review_status == "approved",
        )
        .order_by(KbChunk.id.asc())
        .all()
    )
    if len(chunks) != len(set(target_ids)):
        raise ReleaseError("该历史版本对应的部分片段已缺失或不再处于批准状态，无法安全回滚")

    emb = embedder or _default_embedder()
    records = _build_rag_payloads(chunks, emb)

    if not target.is_active:
        _activate_release(target)
    _sync_rag_chunks(records, mode=resolved_mode)
    db.session.commit()
    db.session.refresh(target)
    _invalidate_rag_cache()
    return _serialize_release(target)


def get_release_overview():
    """获取历史发布版本、线上存量统计与当前待发布变更摘要。"""
    releases = (
        KbRelease.query.order_by(KbRelease.released_at.desc(), KbRelease.id.desc())
        .limit(50)
        .all()
    )
    approved_ids = [
        row[0]
        for row in db.session.query(KbChunk.id)
        .filter_by(review_status="approved")
        .order_by(KbChunk.id.asc())
        .all()
    ]
    known_kb_ids = _known_kb_chunk_ids()
    live_rows = RagChunk.query.filter_by(review_status="approved").all()
    legacy_count = sum(1 for row in live_rows if not _is_kb_managed(row, known_kb_ids))

    active = next((r for r in releases if r.is_active), None)
    current_key = compute_release_key(approved_ids) if approved_ids else None
    has_changes = bool(approved_ids) and (active is None or active.release_key != current_key)
    return {
        "releases": [_serialize_release(r) for r in releases],
        "approved_count": len(approved_ids),
        "live_count": len(live_rows),
        "legacy_count": legacy_count,
        "active_release_id": active.id if active else None,
        "has_unpublished_changes": has_changes,
    }
