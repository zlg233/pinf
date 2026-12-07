"""MinerU v4 批量上传解析客户端单元测试（全离线 mock，不发起外网请求）。"""

import io
import json
import zipfile

import pytest

from utils.kb_mineru import (
    MinerUClient,
    MinerUConfigError,
    MinerUError,
    MinerUTimeoutError,
)


def _make_result_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, content=b""):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.text = content.decode("utf-8", errors="ignore") if isinstance(content, bytes) else str(content)

    def json(self):
        return self._json

    def iter_content(self, chunk_size=8192):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i : i + chunk_size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSession:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.handler("POST", url, kwargs)

    def put(self, url, **kwargs):
        self.calls.append(("PUT", url, kwargs))
        return self.handler("PUT", url, kwargs)

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.handler("GET", url, kwargs)


def test_mineru_parse_file_happy_path(tmp_path):
    source = tmp_path / "abc.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    out_dir = tmp_path / "parsed" / "abc"

    content_list = [
        {"type": "text", "text": "第一章 喂养指南", "text_level": 1, "page_idx": 0},
        {"type": "text", "text": "早产儿应按医嘱监测体重增长。", "page_idx": 2},
    ]
    zip_bytes = _make_result_zip(
        {
            "nested/full.md": "# 第一章 喂养指南\n\n早产儿应按医嘱监测体重增长。",
            "nested/abc_content_list.json": json.dumps(content_list, ensure_ascii=False),
        }
    )

    poll_count = {"n": 0}

    def handler(method, url, kwargs):
        if method == "POST" and url.endswith("/api/v4/file-urls/batch"):
            assert kwargs["headers"]["Authorization"] == "Bearer secret-token"
            return FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "batch_id": "batch-123",
                        "file_urls": ["https://oss.example/upload/1"],
                    },
                },
            )
        if method == "PUT" and url == "https://oss.example/upload/1":
            # OSS 预签名直传不能附带 Content-Type 头
            headers = kwargs.get("headers") or {}
            assert "Content-Type" not in headers
            return FakeResponse(200)
        if method == "GET" and url.endswith("/api/v4/extract-results/batch/batch-123"):
            poll_count["n"] += 1
            if poll_count["n"] == 1:
                return FakeResponse(
                    200,
                    {"code": 0, "data": {"extract_result": [{"state": "running"}]}},
                )
            return FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "extract_result": [
                            {
                                "state": "done",
                                "full_zip_url": "https://cdn.example/result.zip",
                                "data_id": "7",
                            }
                        ]
                    },
                },
            )
        if method == "GET" and url == "https://cdn.example/result.zip":
            return FakeResponse(200, content=zip_bytes)
        raise AssertionError(f"Unexpected call: {method} {url}")

    session = FakeSession(handler)
    client = MinerUClient(
        token="secret-token",
        api_base="https://mineru.net",
        poll_interval=0,
        poll_timeout=10,
        session=session,
        sleep_fn=lambda _: None,
    )

    result = client.parse_file(source, output_dir=out_dir, data_id="7")

    assert result.page_count == 3
    assert len(result.content_list) == 2
    assert "喂养指南" in result.markdown
    assert (out_dir / "full.md").is_file()
    assert (out_dir / "content_list.json").is_file()
    # 临时 zip 解包后应立即清理
    assert not list(out_dir.glob("*.zip"))


def test_mineru_requires_token(tmp_path):
    client = MinerUClient(token="")
    with pytest.raises(MinerUConfigError):
        client.parse_file(tmp_path / "a.pdf", output_dir=tmp_path / "out")


def test_mineru_raises_when_remote_task_fails(tmp_path):
    source = tmp_path / "a.png"
    source.write_bytes(b"\x89PNG\r\n\x1a\n")

    def handler(method, url, kwargs):
        if method == "POST":
            return FakeResponse(
                200,
                {"code": 0, "data": {"batch_id": "b1", "file_urls": ["https://oss/1"]}},
            )
        if method == "PUT":
            return FakeResponse(200)
        return FakeResponse(
            200,
            {
                "code": 0,
                "data": {
                    "extract_result": [{"state": "failed", "err_msg": "图片分辨率过低"}]
                },
            },
        )

    client = MinerUClient(
        token="tok",
        poll_interval=0,
        session=FakeSession(handler),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(MinerUError, match="图片分辨率过低"):
        client.parse_file(source, output_dir=tmp_path / "out")


def test_mineru_times_out_when_polling_never_completes(tmp_path):
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    clock = {"t": 0.0}

    def fake_monotonic():
        clock["t"] += 5.0
        return clock["t"]

    def handler(method, url, kwargs):
        if method == "POST":
            return FakeResponse(
                200,
                {"code": 0, "data": {"batch_id": "b1", "file_urls": ["https://oss/1"]}},
            )
        if method == "PUT":
            return FakeResponse(200)
        return FakeResponse(
            200,
            {"code": 0, "data": {"extract_result": [{"state": "running"}]}},
        )

    client = MinerUClient(
        token="tok",
        poll_interval=0,
        poll_timeout=6,
        session=FakeSession(handler),
        sleep_fn=lambda _: None,
        monotonic_fn=fake_monotonic,
    )
    with pytest.raises(MinerUTimeoutError):
        client.parse_file(source, output_dir=tmp_path / "out")


def test_mineru_ignores_unsafe_zip_paths(tmp_path):
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF-1.4\n%%EOF\n")
    out_dir = tmp_path / "out"
    zip_bytes = _make_result_zip(
        {
            "../../escape.txt": "evil",
            "full.md": "# 正常正文\n\n安全内容。",
            "content_list.json": json.dumps(
                [{"type": "text", "text": "安全内容。", "page_idx": 0}],
                ensure_ascii=False,
            ),
        }
    )

    def handler(method, url, kwargs):
        if method == "POST":
            return FakeResponse(
                200,
                {"code": 0, "data": {"batch_id": "b1", "file_urls": ["https://oss/1"]}},
            )
        if method == "PUT":
            return FakeResponse(200)
        if "extract-results" in url:
            return FakeResponse(
                200,
                {
                    "code": 0,
                    "data": {
                        "extract_result": [
                            {"state": "done", "full_zip_url": "https://cdn/r.zip"}
                        ]
                    },
                },
            )
        return FakeResponse(200, content=zip_bytes)

    client = MinerUClient(
        token="tok",
        poll_interval=0,
        session=FakeSession(handler),
        sleep_fn=lambda _: None,
    )
    result = client.parse_file(source, output_dir=out_dir)
    assert result.markdown.startswith("# 正常正文")
    assert not (tmp_path / "escape.txt").exists()
