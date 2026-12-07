"""知识库候选文档与人工审核接口。"""

import hashlib
import os
import tempfile
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_file, url_for
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.formparser import parse_form_data

from models import db
from models.kb import KbChunk, KbDocument
from routes.admin_content import _page_args
from utils.auth import admin_required
from utils.kb_formats import is_valid_raw_path, mime_for_raw_path, validate_uploaded_file
from utils.kb_release import ReleaseError, get_release_overview, publish_release, rollback_release

admin_kb_bp = Blueprint('admin_kb', __name__)
REVIEW_STATES = ('pending_screen', 'pending_review', 'approved', 'rejected')


def _error(message, code):
    return jsonify(status='error', message=message), code


def _summary(doc):
    return dict(id=doc.id, title=doc.title, status=doc.status, pages=doc.pages,
                mime=doc.mime, allow_third_party=doc.allow_third_party,
                failure_reason=doc.failure_reason, created_at=doc.created_at.isoformat())


def _page(query, serialize):
    page, per_page, *_ = _page_args()
    pager = query.paginate(page=page, per_page=per_page, error_out=False)
    return jsonify(status='success', data=[serialize(row) for row in pager.items],
                   pagination=dict(page=page, perPage=per_page, total=pager.total,
                                   pages=pager.pages, hasNext=pager.has_next, hasPrev=pager.has_prev))


def _chunk(row):
    return dict(id=row.id, document_id=row.document_id, seq=row.seq, content=row.content,
                content_hash=row.content_hash, locator=row.locator, screen_verdict=row.screen_verdict,
                screen_category=row.screen_category, screen_reason=row.screen_reason,
                screen_quality=float(row.screen_quality) if row.screen_quality is not None else None,
                review_status=row.review_status, reviewed_by=row.reviewed_by, review_note=row.review_note,
                reviewed_at=row.reviewed_at.isoformat() if row.reviewed_at else None)


@admin_kb_bp.post('/documents')
@admin_required
def upload_document(current_user):
    if request.mimetype != 'multipart/form-data':
        return _error('请使用 multipart/form-data 上传文档', 415)
    limit = current_app.config['KB_MAX_UPLOAD_BYTES']
    # 先限制整个 multipart 解析，再按文件字节精确校验；另留表单头和标题空间。
    envelope_limit = limit + 64 * 1024
    if request.max_content_length is not None:
        envelope_limit = min(envelope_limit, request.max_content_length)
    try:
        _, form, files = parse_form_data(request.environ, max_content_length=envelope_limit,
                                         max_form_parts=8)
    except RequestEntityTooLarge:
        return _error('文件过大', 413)
    try:
        file = files.get('file')
        title = form.get('title', '').strip()
        consent = form.get('allow_third_party', 'false').strip().lower()
        if not file or not title or consent not in ('true', 'false', '1', '0'):
            return _error('请提供文件、标题和有效的第三方处理选项', 400)
        return _store_document(file.stream, file.filename, title, consent in ('true', '1'), limit)
    finally:
        for _, uploaded in files.items(multi=True):
            uploaded.close()


def _store_document(stream, filename, title, consent, limit):
    directory = Path(current_app.config['KB_STORAGE_DIR'])
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    temp = tempfile.NamedTemporaryFile(dir=directory, delete=False)
    path = Path(temp.name)
    try:
        with temp as output:
            while block := stream.read(min(64 * 1024, limit - size + 1)):
                size += len(block)
                if size > limit:
                    return _error('文件过大', 413)
                digest.update(block)
                output.write(block)
        try:
            ext, mime = validate_uploaded_file(filename, path, size=size)
        except ValueError as exc:
            return _error(str(exc), 415)
        sha = digest.hexdigest()
        key = f'{sha}{ext}'
        try:
            # 同目录硬链接让原件一次性可见；并发上传不会覆盖已发布的原件。
            os.link(path, directory / key)
        except FileExistsError:
            pass
        doc = KbDocument(sha256=sha, title=title, source_type='file', raw_path=key,
                         mime=mime, status='received', allow_third_party=consent)
        db.session.add(doc)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            existing = KbDocument.query.filter_by(sha256=sha).one_or_none()
            if existing is None:
                raise
            return jsonify(status='success', data=_summary(existing)), 200
        return jsonify(status='success', data=_summary(doc)), 201
    finally:
        path.unlink(missing_ok=True)


@admin_kb_bp.get('/documents')
@admin_required
def list_documents(current_user):
    return _page(KbDocument.query.order_by(KbDocument.created_at.desc(), KbDocument.id.desc()), _summary)


@admin_kb_bp.get('/documents/<int:doc_id>')
@admin_required
def document_detail(current_user, doc_id):
    doc = db.session.get(KbDocument, doc_id)
    if doc is None:
        return _error('文档不存在', 404)
    data = _summary(doc)
    data.update(sha256=doc.sha256, source_type=doc.source_type, mime=doc.mime,
                allow_third_party=doc.allow_third_party, parse_engine=doc.parse_engine,
                attempts=doc.attempts, failure_reason=doc.failure_reason,
                next_run_at=doc.next_run_at.isoformat() if doc.next_run_at else None,
                chunk_count=KbChunk.query.filter_by(document_id=doc_id).count(),
                source_url=url_for('.document_source', doc_id=doc_id))
    return jsonify(status='success', data=data)


@admin_kb_bp.get('/documents/<int:doc_id>/source')
@admin_required
def document_source(current_user, doc_id):
    doc = db.session.get(KbDocument, doc_id)
    if doc is None or not is_valid_raw_path(doc.raw_path, doc.sha256):
        return _error('原件不存在', 404)
    path = Path(current_app.config['KB_STORAGE_DIR']).resolve() / doc.raw_path
    if path.is_symlink() or not path.is_file():
        return _error('原件不存在', 404)
    response = send_file(path, mimetype=mime_for_raw_path(doc.raw_path, doc.mime), download_name=doc.raw_path)
    response.cache_control.no_store = True
    response.cache_control.private = True
    return response


@admin_kb_bp.post('/documents/<int:doc_id>/retry')
@admin_required
def retry_document(current_user, doc_id):
    doc = db.session.get(KbDocument, doc_id)
    if doc is None:
        return _error('文档不存在', 404)
    if doc.status != 'failed':
        return _error('仅处理失败的文档支持重试', 409)
    if not doc.allow_third_party:
        return _error('该文档未允许第三方云端解析，请重新上传并勾选同意', 400)
    doc.status = 'received'
    doc.attempts = 0
    doc.next_run_at = None
    doc.failure_reason = None
    db.session.commit()
    return jsonify(status='success', data=_summary(doc))


@admin_kb_bp.get('/chunks')
@admin_required
def list_chunks(current_user):
    status = request.args.get('review_status', 'pending_review')
    if status not in REVIEW_STATES:
        return _error('无效的审核状态', 400)
    query = KbChunk.query.filter_by(review_status=status)
    if 'document_id' in request.args:
        doc_id = request.args.get('document_id', type=int)
        if doc_id is None or not 0 < doc_id <= 2**63 - 1:
            return _error('无效的文档编号', 400)
        query = query.filter_by(document_id=doc_id)
    return _page(query.order_by(KbChunk.document_id, KbChunk.seq, KbChunk.id), _chunk)


@admin_kb_bp.post('/chunks/<chunk_id>/review')
@admin_required
def review_chunk(current_user, chunk_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get('decision') not in ('approved', 'rejected'):
        return _error('审核结论必须为 approved 或 rejected', 400)
    note = data.get('note', '')
    if not isinstance(note, str):
        return _error('审核备注须为文本', 400)
    changed = KbChunk.query.filter_by(id=chunk_id, review_status='pending_review').update(
        dict(review_status=data['decision'], reviewed_by=current_user.id,
             reviewed_at=db.func.now(), review_note=note.strip() or None), synchronize_session=False)
    if changed:
        db.session.commit()
    else:
        db.session.rollback()
    chunk = db.session.get(KbChunk, chunk_id)
    if chunk is None:
        return _error('候选片段不存在', 404)
    if not changed:
        return jsonify(status='error', message='片段已处理或尚未进入待审队列', data=_chunk(chunk)), 409
    return jsonify(status='success', data=_chunk(chunk))


@admin_kb_bp.get('/releases')
@admin_required
def list_releases(current_user):
    return jsonify(status='success', data=get_release_overview())


@admin_kb_bp.post('/releases')
@admin_required
def create_release(current_user):
    data = request.get_json(silent=True)
    if data is not None and not isinstance(data, dict):
        return _error('请求参数格式错误', 400)
    payload = data or {}
    note = payload.get('note', '')
    mode = payload.get('mode', 'merge')
    if not isinstance(note, str):
        return _error('版本备注须为文本', 400)
    if not isinstance(mode, str):
        return _error('发布模式须为文本', 400)
    try:
        release, created = publish_release(current_user.id, note=note, mode=mode)
    except ReleaseError as exc:
        return _error(str(exc), exc.status_code)
    return jsonify(status='success', data=release), (201 if created else 200)


@admin_kb_bp.post('/releases/<int:release_id>/rollback')
@admin_required
def rollback_kb_release(current_user, release_id):
    data = request.get_json(silent=True)
    if data is not None and not isinstance(data, dict):
        return _error('请求参数格式错误', 400)
    mode = (data or {}).get('mode', 'merge')
    if not isinstance(mode, str):
        return _error('发布模式须为文本', 400)
    try:
        release = rollback_release(release_id, current_user.id, mode=mode)
    except ReleaseError as exc:
        return _error(str(exc), exc.status_code)
    return jsonify(status='success', data=release)
