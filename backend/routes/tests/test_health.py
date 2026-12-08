"""健康检查接口状态码测试：数据库异常必须返回 503，方便容器和 CI 准确探活。"""

import importlib
import sys


def _load_health_status(monkeypatch):
    # config.py 在导入期校验 DATABASE_URL 前缀，测试环境无须连接真实库
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:test@localhost:5432/test")
    if "app" in sys.modules:
        return sys.modules["app"]._health_status
    module = importlib.import_module("app")
    return module._health_status


def test_health_status_returns_200_when_db_ok(monkeypatch):
    health_status = _load_health_status(monkeypatch)
    payload, code = health_status(None)
    assert code == 200
    assert payload["status"] == "ok"
    assert payload["data"]["database"] == "ok"


def test_health_status_returns_503_when_db_fails(monkeypatch):
    health_status = _load_health_status(monkeypatch)
    payload, code = health_status(RuntimeError("connection refused"))
    assert code == 503
    assert payload["status"] == "error"
    assert payload["data"]["database"] == "unavailable"
    assert "connection refused" not in payload["data"]["database"]
