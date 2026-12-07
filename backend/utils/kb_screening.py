"""候选片段 AI 初筛模块（规则过滤 + n8n DeepSeek Webhook，绝不绕过人工审核锁）。"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

import requests
from requests.auth import HTTPBasicAuth

_TOC_LINE_RE = re.compile(r"(?:\.{4,}|…{2,}|·{4,})\s*\d+\s*$")
_COPYRIGHT_RE = re.compile(r"(?:ISBN\s*[\d\-X]+|版权所有|著作权所有|翻印必究)", re.IGNORECASE)
_REFERENCE_HEADER_RE = re.compile(r"^(?:参考文献|References)\b", re.IGNORECASE)


@dataclass
class ScreenDecision:
    verdict: str | None  # "accept" | "reject" | None
    category: str | None
    quality: Decimal | None
    reason: str
    used_llm: bool = False


def _deterministic_noise_reason(content, min_chars=40):
    text = (content or "").strip()
    if len(text) < min_chars:
        return f"规则初筛：片段过短（<{min_chars}字），建议核查或驳回"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines:
        toc_hits = sum(1 for line in lines if _TOC_LINE_RE.search(line))
        if toc_hits >= 2 or (lines[0] in ("目录", "目 录") and toc_hits >= 1):
            return "规则初筛：疑似目录页，建议驳回"
        if _REFERENCE_HEADER_RE.match(lines[0]):
            return "规则初筛：疑似参考文献列表，建议驳回"
    if _COPYRIGHT_RE.search(text) and len(text) < 220:
        return "规则初筛：疑似版权或出版信息页，建议驳回"
    return None


def _normalize_verdict(raw):
    value = str(raw or "").strip().lower()
    if value in ("accept", "keep", "pass", "approve"):
        return "accept"
    if value in ("reject", "drop", "discard"):
        return "reject"
    return None


def _normalize_quality(raw):
    if raw is None or raw == "":
        return None
    try:
        val = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    if val < 0:
        return Decimal("0")
    if val > 1:
        return Decimal("1")
    return val.quantize(Decimal("0.01"))


def screen_chunk(
    chunk_id,
    document_title,
    content,
    locator,
    webhook_url="",
    auth=None,
    timeout=8,
    retries=2,
    min_chars=40,
    post_fn=None,
):
    """对单条候选片段做初筛，返回建议结论（绝不直接批准或驳回）。"""
    noise_reason = _deterministic_noise_reason(content, min_chars=min_chars)
    if noise_reason:
        return ScreenDecision(
            verdict="reject",
            category="noise",
            quality=Decimal("0.10"),
            reason=noise_reason,
            used_llm=False,
        )

    webhook_url = (webhook_url or "").strip()
    if not webhook_url:
        return ScreenDecision(
            verdict=None,
            category=None,
            quality=None,
            reason="未配置 AI 初筛接口，已直接转人工复审",
            used_llm=False,
        )

    poster = post_fn or requests.post
    http_auth = HTTPBasicAuth(auth[0], auth[1]) if auth and auth[0] and auth[1] else None
    payload = {
        "chunk_id": chunk_id,
        "document_title": document_title,
        "content": content,
        "locator": locator,
    }

    for _ in range(max(1, retries + 1)):
        try:
            resp = poster(webhook_url, json=payload, auth=http_auth, timeout=timeout)
            if resp.status_code >= 400:
                continue
            body = resp.json()
            if isinstance(body, dict) and isinstance(body.get("data"), dict):
                body = body["data"]
            if not isinstance(body, dict):
                continue
            verdict = _normalize_verdict(body.get("verdict"))
            category = str(body.get("category") or "").strip() or None
            quality = _normalize_quality(body.get("quality"))
            reason = str(body.get("reason") or "").strip() or "AI 初筛已完成"
            return ScreenDecision(
                verdict=verdict,
                category=category,
                quality=quality,
                reason=reason[:500],
                used_llm=True,
            )
        except Exception:  # noqa: BLE001 - 初筛故障降级转人工，不阻塞流水线
            continue

    return ScreenDecision(
        verdict=None,
        category=None,
        quality=None,
        reason="AI 初筛超时或调用失败，已转人工复审",
        used_llm=False,
    )
