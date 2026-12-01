"""审核台静态路由：https://backend.pinf.top/rag/"""
import pytest
from flask import Flask

from utils import admin_console


@pytest.fixture
def console_client(tmp_path, monkeypatch):
    (tmp_path / 'index.html').write_text('<html>kb console</html>', encoding='utf-8')
    (tmp_path / 'review.css').write_text('body{color:#111}', encoding='utf-8')
    monkeypatch.setattr(admin_console, 'CONSOLE_DIR', str(tmp_path))

    application = Flask(__name__)
    admin_console.register_console_routes(application)
    return application.test_client()


def test_index_is_served_under_rag(console_client):
    response = console_client.get('/rag/')

    assert response.status_code == 200
    assert b'kb console' in response.data
    assert response.headers['Cache-Control'] == 'no-store'
    assert response.headers['X-Frame-Options'] == 'DENY'


def test_bare_rag_redirects_to_trailing_slash(console_client):
    response = console_client.get('/rag')

    assert response.status_code == 308
    assert response.headers['Location'].endswith('/rag/')


def test_assets_are_served_with_nosniff(console_client):
    response = console_client.get('/rag/review.css')

    assert response.status_code == 200
    assert b'color:#111' in response.data
    assert response.headers['X-Content-Type-Options'] == 'nosniff'


def test_missing_asset_returns_404(console_client):
    assert console_client.get('/rag/missing.js').status_code == 404


def test_parent_directory_escape_is_rejected(console_client):
    response = console_client.get('/rag/%2e%2e/app.py')

    assert response.status_code in (400, 404)


def test_console_routes_do_not_shadow_api(console_client):
    # /api 前缀仍应 404（本测试 app 未注册业务蓝图），说明 /rag 路由没有吞掉其它路径
    assert console_client.get('/api/health').status_code == 404
