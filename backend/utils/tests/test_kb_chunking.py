"""MinerU 解析产物分块单元测试。"""

import re

from utils.kb_chunking import build_chunks_from_mineru

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
DOC_SHA = "a" * 64


def test_pdf_content_list_uses_one_based_locator_and_heading_context():
    content_list = [
        {"type": "text", "text": "第三章 家庭护理", "text_level": 1, "page_idx": 11},
        {
            "type": "text",
            "text": "早产儿出院后需要保持室内温度在 24 至 26 摄氏度。家长每次喂奶前应洗净双手，避免交叉感染。",
            "page_idx": 11,
        },
        {"type": "text", "text": "- 12 -", "page_idx": 11},  # 纯页码噪声应忽略
    ]
    chunks = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="application/pdf",
        content_list=content_list,
        markdown="",
        max_chars=380,
    )

    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk["locator"] == "pdf:12"
    assert chunk["seq"] == 0
    assert "第三章 家庭护理" in chunk["content"]
    assert "24 至 26 摄氏度" in chunk["content"]
    assert "- 12 -" not in chunk["content"]
    assert HEX64_RE.match(chunk["id"])
    assert HEX64_RE.match(chunk["content_hash"])


def test_long_paragraph_splits_cleanly_at_sentence_boundaries():
    sentences = [
        f"第{i}条建议：早产儿随访时应记录体重、身长和头围变化，并绘制生长曲线。"
        for i in range(1, 10)
    ]
    content_list = [{"type": "text", "text": "".join(sentences), "page_idx": 4}]

    chunks = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="application/pdf",
        content_list=content_list,
        markdown="",
        max_chars=120,
    )

    assert len(chunks) >= 2
    for chunk in chunks:
        assert chunk["locator"] == "pdf:5"
        assert len(chunk["content"]) <= 120
        assert chunk["content"].endswith("。")


def test_table_block_converted_to_readable_chunk():
    content_list = [
        {
            "type": "table",
            "table_caption": ["表 1 常见喂养频率参考"],
            "table_body": "<table><tr><th>月龄</th><th>每日次数</th></tr><tr><td>0-1月</td><td>8-12次</td></tr></table>",
            "page_idx": 2,
        }
    ]
    chunks = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="application/pdf",
        content_list=content_list,
        markdown="",
        max_chars=380,
    )

    assert len(chunks) == 1
    assert "表 1 常见喂养频率参考" in chunks[0]["content"]
    assert "0-1月" in chunks[0]["content"]
    assert "8-12次" in chunks[0]["content"]
    assert "<table>" not in chunks[0]["content"]
    assert chunks[0]["locator"] == "pdf:3"


def test_image_and_docx_locator_prefixes():
    content_list = [{"type": "text", "text": "拍背排痰方法：手掌呈空心杯状轻拍背部。", "page_idx": 0}]
    img_chunks = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="image/png",
        content_list=content_list,
        markdown="",
    )
    docx_chunks = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        content_list=content_list,
        markdown="",
    )

    assert img_chunks[0]["locator"] == "image:1"
    assert docx_chunks[0]["locator"] == "docx:1"


def test_markdown_fallback_and_deterministic_ids():
    markdown = "# 发热处理\n\n体温超过 38.5 摄氏度时应密切观察精神状态，必要时及时就医。\n\n## 就医指征\n\n出现呼吸急促、抽搐或拒奶时应立即前往急诊。"
    first = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="application/pdf",
        content_list=[],
        markdown=markdown,
        max_chars=100,
    )
    second = build_chunks_from_mineru(
        doc_sha256=DOC_SHA,
        mime="application/pdf",
        content_list=[],
        markdown=markdown,
        max_chars=100,
    )

    assert len(first) == 2
    assert first[0]["locator"].startswith("md:section:")
    assert [c["id"] for c in first] == [c["id"] for c in second]
