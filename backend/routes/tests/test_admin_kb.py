import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from threading import Barrier

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from models import db
from models.rag_chunk import RagChunk
from models.user import User

BASE = '/api/admin/kb'
PDF = b'%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n'


@pytest.fixture
def kb(tmp_path):
    from routes.admin_kb import admin_kb_bp

    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f'sqlite:///{tmp_path}/test.db',
                      JWT_SECRET_KEY='a' * 32, KB_STORAGE_DIR=tmp_path / 'originals',
                      KB_MAX_UPLOAD_BYTES=1024)
    db.init_app(app)
    JWTManager(app)
    app.register_blueprint(admin_kb_bp, url_prefix=BASE)
    with app.app_context():
        db.create_all()
        users = [User(role=r) for r in ['admin', 'admin', 'user']]
        db.session.add_all(users)
        db.session.commit()
        headers = [{'Authorization': 'Bearer ' + create_access_token(identity=str(u.id))} for u in users]
    yield app, app.test_client(), headers
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def upload(client, headers, content=PDF, **fields):
    return client.post(BASE + '/documents', headers=headers, data={
        'title': '手册', 'file': (BytesIO(content), '../../escape.pdf'), **fields})


@pytest.mark.parametrize('method,path', [('post', '/documents'), ('get', '/documents'),
    ('get', '/documents/1'), ('get', '/documents/1/source'), ('get', '/chunks'),
    ('post', '/chunks/x/review')])
def test_requires_admin(kb, method, path):
    _, client, headers = kb
    call = getattr(client, method)
    assert call(BASE + path).status_code == 401
    assert call(BASE + path, headers=headers[2]).status_code == 403


def test_upload_list_detail_and_source(kb):
    app, client, (admin, *_) = kb
    first = upload(client, admin, allow_third_party='true')
    assert first.status_code == 201
    doc_id = first.json['data']['id']
    second = upload(client, admin, title='其他')
    assert second.status_code == 200 and second.json['data']['id'] == doc_id
    detail = client.get(f'{BASE}/documents/{doc_id}', headers=admin).json['data']
    assert detail['chunk_count'] == 0 and detail['status'] == 'received'
    assert detail['title'] == '手册' and detail['allow_third_party'] is True
    with client.get(detail['source_url'], headers=admin) as source:
        assert source.mimetype == 'application/pdf' and source.data == PDF
        assert 'no-store' in source.headers['Cache-Control']
    stored, = app.config['KB_STORAGE_DIR'].iterdir()
    assert stored.stem == hashlib.sha256(PDF).hexdigest()
    assert upload(client, admin, PDF.replace(b'1.4', b'1.5')).status_code == 201
    page = client.get(BASE + '/documents?page=2&per_page=1', headers=admin).json
    assert page['data'][0]['id'] == doc_id and page['pagination']['total'] == 2
    assert client.get(BASE + '/documents?per_page=100', headers=admin).json['pagination']['perPage'] == 50
    for suffix in ['', '/source']:
        assert client.get(BASE + '/documents/999' + suffix, headers=admin).status_code == 404


@pytest.mark.parametrize('content,status', [(b'not pdf', 415), (b'%PDF-1.7\ntruncated', 415),
                                          (PDF + b' ' * 1024, 413)])
def test_invalid_upload_leaves_no_files(kb, content, status):
    app, client, (admin, *_) = kb
    assert upload(client, admin, content).status_code == status
    assert not list(app.config['KB_STORAGE_DIR'].glob('*'))
    assert client.get(BASE + '/documents', headers=admin).json['data'] == []


def test_upload_metadata_and_queue_filter_validation(kb):
    _, client, (admin, *_) = kb
    assert client.post(BASE + '/documents', headers=admin, json={}).status_code == 415
    assert upload(client, admin, title='  ').status_code == 400
    assert upload(client, admin, allow_third_party='maybe').status_code == 400
    doc_id = upload(client, admin).json['data']['id']
    assert client.get(f'{BASE}/documents/{doc_id}', headers=admin).json['data']['allow_third_party'] is False
    for query in ['review_status=unknown', 'document_id=x', 'document_id=0']:
        assert client.get(BASE + '/chunks?' + query, headers=admin).status_code == 400


def test_storage_survives_failed_metadata_commit(kb, monkeypatch):
    app, client, (admin, *_) = kb

    def fail():
        raise RuntimeError('commit failed')

    with monkeypatch.context() as patch:
        patch.setattr(db.session, 'commit', fail)
        with pytest.raises(RuntimeError, match='commit failed'):
            upload(client, admin)
    original, = app.config['KB_STORAGE_DIR'].iterdir()
    assert original.read_bytes() == PDF
    assert client.get(BASE + '/documents', headers=admin).json['data'] == []
    assert upload(client, admin).status_code == 201
    assert list(app.config['KB_STORAGE_DIR'].iterdir()) == [original]


def test_source_validates_stored_key(kb):
    from models.kb import KbDocument

    app, client, (admin, *_) = kb
    doc_id = upload(client, admin).json['data']['id']
    with app.app_context():
        doc = db.session.get(KbDocument, doc_id)
        doc.raw_path = '../test.db'
        db.session.commit()
    assert client.get(f'{BASE}/documents/{doc_id}/source', headers=admin).status_code == 404


def seed_chunks(kb):
    from models.kb import KbChunk

    app, client, (admin, *_) = kb
    doc_id = upload(client, admin).json['data']['id']
    ids = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(3)]
    with app.app_context():
        for i in reversed(range(3)):
            db.session.add(KbChunk(id=ids[i], document_id=doc_id, seq=i, content='候选正文',
                content_hash=ids[i], locator=f'p.{i + 1}', screen_verdict='keep',
                review_status='pending_screen' if i == 2 else 'pending_review'))
        db.session.add(RagChunk(id='live', content='原有正文', embedding=b'abc', meta={'p': 1},
            model_id='live-model', reviewed_by='既有审核人', reviewed_at=date.today()))
        db.session.commit()
    return doc_id, ids


def test_queue_and_review(kb):
    app, client, (admin, *_) = kb
    doc, ids = seed_chunks(kb)
    queue = BASE + f'/chunks?document_id={doc}&per_page=1'
    for index in range(2):
        result = client.get(queue + f'&page={index+1}', headers=admin).json
        assert result['pagination']['total'] == 2
        chunk, = result['data']
        assert (chunk['id'], chunk['content'], chunk['locator'], chunk['screen_verdict']) == (
            ids[index], '候选正文', f'p.{index+1}', 'keep')
    review = BASE + '/chunks/' + ids[0] + '/review'
    for invalid in [[], {'decision': 'pending_review'}]:
        assert client.post(review, json=invalid, headers=admin).status_code == 400
    data = client.post(review, json={'decision': 'rejected', 'note': ' 原文不符 ',
                       'reviewed_by': 999}, headers=admin).json['data']
    assert data['review_note'] == '原文不符' and data['reviewed_by'] == 1 and data['reviewed_at']
    conflict = client.post(review, json={'decision': 'approved'}, headers=admin)
    assert conflict.status_code == 409 and conflict.json['data'] == data
    assert client.get(queue + '&review_status=rejected', headers=admin).json['data'] == [data]
    for key, status in [('missing', 404), (ids[2], 409), (ids[1], 200)]:
        assert client.post(f'{BASE}/chunks/{key}/review', headers=admin,
                           json={'decision': 'approved'}).status_code == status
    assert client.get(f'{BASE}/documents/{doc}', headers=admin).json['data']['chunk_count'] == 3
    with app.app_context():
        live, = RagChunk.query.all()
        assert (live.id, live.content, live.embedding, live.meta) == ('live', '原有正文', b'abc', {'p': 1})


def test_concurrent_upload_and_review(kb):
    app, _, headers = kb
    _, ids = seed_chunks(kb)
    barrier = Barrier(2)

    def compete(i):
        client = app.test_client()
        barrier.wait(timeout=10)
        uploaded = upload(client, headers[i], PDF.replace(b'1.4', b'1.6'))
        barrier.wait(timeout=10)
        reviewed = client.post(f'{BASE}/chunks/{ids[0]}/review', headers=headers[i],
            json={'decision': ['approved', 'rejected'][i], 'note': '审核'})
        return uploaded.status_code, uploaded.json['data']['id'], reviewed.status_code, reviewed.json['data']

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(compete, range(2))
    assert {a[0], b[0]} == {200, 201} and a[1] == b[1]
    assert {a[2], b[2]} == {200, 409} and a[3] == b[3]


def test_reject_without_note_is_allowed(kb):
    app, client, (admin, *_) = kb
    _, ids = seed_chunks(kb)
    data = client.post(BASE + '/chunks/' + ids[1] + '/review',
                       json={'decision': 'rejected'}, headers=admin).json['data']
    assert data['review_status'] == 'rejected' and data['review_note'] is None
