"""MinerU v4 云端批量解析客户端（预签名上传 → 轮询结果 → 安全解包）。"""

from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import tempfile
import time
import zipfile

import requests


class MinerUError(RuntimeError):
    """MinerU 解析调用失败。"""


class MinerUConfigError(MinerUError):
    """缺少 MinerU 配置（如 MINERU_TOKEN）。"""


class MinerUTimeoutError(MinerUError):
    """MinerU 轮询结果超时。"""


@dataclass
class MinerUResult:
    markdown: str
    content_list: list
    page_count: int
    markdown_path: Path | None = None
    content_list_path: Path | None = None


def _is_safe_zip_member(name):
    if not name or name.endswith("/"):
        return False
    pure = PurePosixPath(name.replace("\\", "/"))
    if pure.is_absolute():
        return False
    return ".." not in pure.parts


def _compute_page_count(content_list):
    max_page = -1
    for item in content_list or []:
        if not isinstance(item, dict):
            continue
        page_idx = item.get("page_idx")
        if isinstance(page_idx, int) and page_idx >= 0:
            max_page = max(max_page, page_idx)
    return max_page + 1 if max_page >= 0 else 1


class MinerUClient:
    """MinerU Online API v4 客户端，仅依赖 requests 和标准库。"""

    def __init__(
        self,
        token,
        api_base="https://mineru.net",
        model_version="vlm",
        request_timeout=30,
        poll_interval=5,
        poll_timeout=600,
        session=None,
        sleep_fn=time.sleep,
        monotonic_fn=time.monotonic,
    ):
        self.token = (token or "").strip()
        self.api_base = (api_base or "https://mineru.net").rstrip("/")
        self.model_version = model_version or "vlm"
        self.request_timeout = request_timeout
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.session = session or requests
        self.sleep = sleep_fn
        self.monotonic = monotonic_fn

    def _auth_headers(self, json_body=False):
        headers = {"Authorization": f"Bearer {self.token}"}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _request_upload_url(self, filename, data_id):
        url = f"{self.api_base}/api/v4/file-urls/batch"
        payload = {
            "files": [{"name": filename, "data_id": str(data_id)}],
            "model_version": self.model_version,
        }
        resp = self.session.post(
            url,
            headers=self._auth_headers(json_body=True),
            json=payload,
            timeout=self.request_timeout,
        )
        if resp.status_code >= 400:
            raise MinerUError(f"申请 MinerU 上传链接失败: HTTP {resp.status_code}")
        body = resp.json()
        if not isinstance(body, dict) or body.get("code") != 0:
            raise MinerUError(f"MinerU 申请上传链接返回异常: {body}")
        data = body.get("data") or {}
        batch_id = data.get("batch_id")
        file_urls = data.get("file_urls") or []
        if not batch_id or not file_urls:
            raise MinerUError("MinerU 未返回 batch_id 或上传链接")
        return batch_id, file_urls[0]

    def _upload_bytes(self, upload_url, file_path):
        # 预签名直传禁止设置 Content-Type，否则 OSS 签名校验可能失败
        with open(file_path, "rb") as fp:
            resp = self.session.put(
                upload_url,
                data=fp,
                timeout=max(self.request_timeout, 120),
            )
        if resp.status_code >= 400:
            raise MinerUError(f"上传原件至 MinerU 失败: HTTP {resp.status_code}")

    def _poll_result(self, batch_id):
        url = f"{self.api_base}/api/v4/extract-results/batch/{batch_id}"
        deadline = self.monotonic() + self.poll_timeout
        while True:
            resp = self.session.get(
                url,
                headers=self._auth_headers(),
                timeout=self.request_timeout,
            )
            if resp.status_code >= 400:
                raise MinerUError(f"查询 MinerU 结果失败: HTTP {resp.status_code}")
            body = resp.json()
            if not isinstance(body, dict) or body.get("code") != 0:
                raise MinerUError(f"查询 MinerU 结果返回异常: {body}")
            results = (body.get("data") or {}).get("extract_result") or []
            if results:
                item = results[0]
                state = (item.get("state") or "").lower()
                if state == "done":
                    zip_url = item.get("full_zip_url")
                    if not zip_url:
                        raise MinerUError("MinerU 解析完成但未返回压缩包链接")
                    return zip_url
                if state == "failed":
                    err_msg = item.get("err_msg") or "MinerU 远端解析失败"
                    raise MinerUError(err_msg)
            if self.monotonic() >= deadline:
                raise MinerUTimeoutError(f"MinerU 解析超时（batch_id={batch_id}）")
            if self.poll_interval > 0:
                self.sleep(self.poll_interval)

    def _download_and_extract(self, zip_url, output_dir):
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        temp_zip = tempfile.NamedTemporaryFile(dir=output_dir, suffix=".zip", delete=False)
        zip_path = Path(temp_zip.name)
        try:
            with self.session.get(zip_url, stream=True, timeout=max(self.request_timeout, 120)) as resp:
                if resp.status_code >= 400:
                    raise MinerUError(f"下载 MinerU 结果包失败: HTTP {resp.status_code}")
                with temp_zip as out:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if chunk:
                            out.write(chunk)

            markdown_text = ""
            content_list = []
            with zipfile.ZipFile(zip_path, "r") as zf:
                safe_names = [name for name in zf.namelist() if _is_safe_zip_member(name)]
                md_name = _pick_markdown_member(safe_names)
                cl_name = _pick_content_list_member(safe_names)
                if md_name:
                    markdown_text = zf.read(md_name).decode("utf-8", errors="replace")
                if cl_name:
                    raw_json = zf.read(cl_name).decode("utf-8", errors="replace")
                    parsed = json.loads(raw_json)
                    if isinstance(parsed, list):
                        content_list = parsed

            md_path = output_dir / "full.md"
            cl_path = output_dir / "content_list.json"
            md_path.write_text(markdown_text, encoding="utf-8")
            cl_path.write_text(json.dumps(content_list, ensure_ascii=False, indent=2), encoding="utf-8")
            return MinerUResult(
                markdown=markdown_text,
                content_list=content_list,
                page_count=_compute_page_count(content_list),
                markdown_path=md_path,
                content_list_path=cl_path,
            )
        finally:
            zip_path.unlink(missing_ok=True)

    def parse_file(self, file_path, output_dir, data_id=""):
        if not self.token:
            raise MinerUConfigError("未配置 MINERU_TOKEN")
        path = Path(file_path)
        if not path.is_file():
            raise MinerUError(f"待解析原件不存在: {path}")
        batch_id, upload_url = self._request_upload_url(path.name, data_id or path.stem)
        self._upload_bytes(upload_url, path)
        zip_url = self._poll_result(batch_id)
        return self._download_and_extract(zip_url, output_dir)


def _pick_markdown_member(names):
    for name in names:
        if PurePosixPath(name).name.lower() == "full.md":
            return name
    for name in names:
        if name.lower().endswith(".md"):
            return name
    return None


def _pick_content_list_member(names):
    for name in names:
        base = PurePosixPath(name).name.lower()
        if base == "content_list.json" or base.endswith("_content_list.json"):
            return name
    for name in names:
        base = PurePosixPath(name).name.lower()
        if "content_list" in base and base.endswith(".json"):
            return name
    return None
