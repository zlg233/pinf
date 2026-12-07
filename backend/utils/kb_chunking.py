"""MinerU 解析产物分块器（沿用句子边界切分思想，保留页码定位）。"""

import hashlib
from html.parser import HTMLParser
import re

SENTENCE_END = "。！？；!?;"
CLAUSE_END = "，、：,:"

_PAGE_NOISE_RE = re.compile(r"^(?:[-—–·\s]*\d{1,4}[-—–·\s]*|第\s*\d{1,4}\s*页)$")
_WHITESPACE_RE = re.compile(r"[ \t]+")


class _HtmlTableParser(HTMLParser):
    """把 MinerU 输出的 HTML table_body 转为纯文本行。"""

    def __init__(self):
        super().__init__()
        self.rows = []
        self._current_row = None
        self._current_cell = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "tr":
            self._current_row = []
        elif tag in ("td", "th") and self._current_row is not None:
            self._current_cell = []

    def handle_data(self, data):
        if self._current_cell is not None:
            self._current_cell.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self._current_cell is not None:
            text = _normalize_inline("".join(self._current_cell))
            self._current_row.append(text)
            self._current_cell = None
        elif tag == "tr" and self._current_row is not None:
            if any(cell for cell in self._current_row):
                self.rows.append(" | ".join(self._current_row))
            self._current_row = None


def _normalize_inline(text):
    return _WHITESPACE_RE.sub(" ", (text or "").replace("\r", "")).strip()


def _html_table_to_text(html_body):
    parser = _HtmlTableParser()
    parser.feed(html_body or "")
    parser.close()
    if parser.rows:
        return "\n".join(parser.rows)
    plain = re.sub(r"<[^>]+>", " ", html_body or "")
    return _normalize_inline(plain)


def _is_noise(text):
    cleaned = _normalize_inline(text)
    if not cleaned:
        return True
    return bool(_PAGE_NOISE_RE.match(cleaned))


def _locator_prefix(mime):
    mime = (mime or "").lower()
    if mime == "application/pdf":
        return "pdf"
    if mime.startswith("image/"):
        return "image"
    if "wordprocessingml" in mime or mime == "application/msword":
        return "docx"
    return "doc"


def _split_by_delimiters(text, delimiters):
    pieces, buf = [], ""
    for ch in text:
        buf += ch
        if ch in delimiters:
            if buf.strip():
                pieces.append(buf)
            buf = ""
    if buf.strip():
        pieces.append(buf)
    return pieces


def split_text_by_chars(text, max_chars=380):
    """按句末标点 → 分句标点 → 硬切的降级顺序拆分长文本，避免把一句话拦腰切断。"""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks = []
    current = ""

    def flush():
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
            current = ""

    for sentence in _split_by_delimiters(text, SENTENCE_END):
        if len(current) + len(sentence) <= max_chars:
            current += sentence
            continue
        flush()
        if len(sentence) <= max_chars:
            current = sentence
            continue
        for clause in _split_by_delimiters(sentence, SENTENCE_END + CLAUSE_END):
            if len(current) + len(clause) <= max_chars:
                current += clause
                continue
            flush()
            if len(clause) <= max_chars:
                current = clause
                continue
            for idx in range(0, len(clause), max_chars):
                piece = clause[idx : idx + max_chars].strip()
                if piece:
                    chunks.append(piece)
    flush()
    return chunks


def _extract_block_text(block):
    block_type = (block.get("type") or "text").lower()
    if block_type == "table":
        captions = block.get("table_caption") or []
        if isinstance(captions, str):
            captions = [captions]
        caption_text = " ".join(_normalize_inline(c) for c in captions if _normalize_inline(c))
        table_text = _html_table_to_text(block.get("table_body") or block.get("text") or "")
        parts = [p for p in (caption_text, table_text) if p]
        return "\n".join(parts), False
    if block_type == "image":
        captions = block.get("img_caption") or block.get("image_caption") or []
        if isinstance(captions, str):
            captions = [captions]
        return " ".join(_normalize_inline(c) for c in captions if _normalize_inline(c)), False
    text = _normalize_inline(block.get("text") or "")
    is_heading = block_type in ("title", "heading") or block.get("text_level") is not None
    return text, is_heading


def _pack_units(units, max_chars):
    """把同定位（同页）相邻小段落合并进预算内，保留标题前缀。"""
    packed = []
    buf_locator = None
    buf_heading = ""
    buf_parts = []
    buf_len = 0

    def flush():
        nonlocal buf_locator, buf_heading, buf_parts, buf_len
        if not buf_parts:
            return
        body = "\n".join(buf_parts).strip()
        if buf_heading and not body.startswith(buf_heading):
            full = f"{buf_heading}\n{body}"
        else:
            full = body
        for piece in split_text_by_chars(full, max_chars=max_chars):
            packed.append((buf_locator, piece))
        buf_locator = None
        buf_parts = []
        buf_len = 0

    for locator, heading, text in units:
        prefix_len = (len(heading) + 1) if heading else 0
        body_budget = max(40, max_chars - prefix_len)

        if len(text) > body_budget:
            flush()
            for piece in split_text_by_chars(text, max_chars=body_budget):
                full = f"{heading}\n{piece}" if heading and not piece.startswith(heading) else piece
                packed.append((locator, full))
            continue

        same_group = buf_locator == locator and buf_heading == heading
        added = len(text) + (1 if buf_parts else 0)
        if not same_group or (buf_len + added > body_budget):
            flush()
            buf_locator = locator
            buf_heading = heading
            buf_parts = [text]
            buf_len = len(text)
        else:
            buf_parts.append(text)
            buf_len += added

    flush()
    return packed


def _units_from_content_list(content_list, mime):
    prefix = _locator_prefix(mime)
    units = []
    current_heading = ""
    for block in content_list or []:
        if not isinstance(block, dict):
            continue
        text, is_heading = _extract_block_text(block)
        if _is_noise(text):
            continue
        if is_heading:
            current_heading = text
            continue
        page_idx = block.get("page_idx")
        page_num = page_idx + 1 if isinstance(page_idx, int) and page_idx >= 0 else 1
        locator = f"{prefix}:{page_num}"
        units.append((locator, current_heading, text))
    return units


def _units_from_markdown(markdown):
    units = []
    current_heading = ""
    section_idx = 0
    for raw_para in re.split(r"\n\s*\n", (markdown or "").replace("\r\n", "\n")):
        para = raw_para.strip()
        if not para:
            continue
        if para.startswith("#"):
            heading = para.lstrip("#").strip()
            if heading:
                current_heading = heading
                section_idx += 1
            continue
        cleaned = _normalize_inline(para)
        if _is_noise(cleaned):
            continue
        section_idx = max(section_idx, 1)
        units.append((f"md:section:{section_idx}", current_heading, cleaned))
    return units


def build_chunks_from_mineru(doc_sha256, mime, content_list, markdown, max_chars=380):
    """将 MinerU 解析产物切分为符合 kb_chunks 约束的候选片段列表。"""
    units = _units_from_content_list(content_list, mime)
    if not units and markdown:
        units = _units_from_markdown(markdown)

    packed = _pack_units(units, max_chars=max_chars)
    results = []
    for seq, (locator, content) in enumerate(packed):
        content = content.strip()
        if not content:
            continue
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        chunk_id = hashlib.sha256(
            f"{doc_sha256}:{seq}:{content_hash}".encode("utf-8")
        ).hexdigest()
        results.append(
            {
                "id": chunk_id,
                "seq": seq,
                "content": content,
                "content_hash": content_hash,
                "locator": locator,
            }
        )
    return results
