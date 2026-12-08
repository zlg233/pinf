"""把公众号 HTML 归一化成三端（小程序 / App / web）都能直接渲染的版本。

公众号原文其实有很强的版式（字号、背景块、flex 卡片），但直接搬进小程序
的 rich-text 会字号失控、卡片溢出。所以这里做的是**翻译**而不是删除：

- 字号 → 我们的档位（标题 20 / 小标题 17 / 正文 15 / 图注 12）
- 带背景的块 → 引用块（浅底 + 左侧竖线）
- 带边框或圆角的块 → 卡片块（圆角 + 内边距）
- 图片 → 宽度自适应，去掉固定像素宽高
- 颜色统一到 Organic 调色板，避免和 App 风格打架

规则纯函数、幂等；原文保存在 articles.content，本结果存 content_normalized。
"""

import html
import re

DANGEROUS_TAGS = ("script", "style", "iframe", "video", "object", "embed", "noscript", "svg")
DROP_ATTR_PREFIXES = ("data-", "on")
DROP_ATTRS = {
    "class",
    "id",
    "width",
    "height",
    "style",
    "visibility",
    "loading",
    "leaf",
    "nodeleaf",
    # Word 导出的 <font face="宋体|Arial|Times New Roman">，保留会在设备上触发字体回退，
    # 中文段落出现方块/错字形，统一交给我们的调色板
    "face",
}
VOID_TAGS = {"img", "br", "hr", "input", "source"}
BLOCK_TAGS = {"p", "section", "div", "li", "ul", "ol", "td", "th", "blockquote"}
HEADING_LEVELS = {"h1": "title", "h2": "subtitle", "h3": "subtitle", "h4": "body", "h5": "body", "h6": "body"}
WORD_WRAPPER_TAGS = {"o:p"}
OFFICE_PREFIXES = ("o:", "w:", "v:")
INLINE_TAGS = {"span", "font"}

IMG_STYLE = "display:block;width:100%;height:auto;border-radius:8px;margin:8px 0"

PALETTE = {
    "title": "font-size:22px;font-weight:600;color:#2F2F2F;line-height:1.5;margin:24px 0 12px",
    "subtitle": "font-size:18px;font-weight:600;color:#2F2F2F;line-height:1.6;margin:20px 0 10px",
    "body": "font-size:15px;color:#4A4A4A;line-height:1.8;margin:0 0 12px",
    "body_inline": "font-size:15px;font-weight:400;color:#4A4A4A",
    "caption": "font-size:12px;color:#999999;line-height:1.6;text-align:center;margin:8px 0 16px",
    "quote": (
        "font-size:15px;color:#5A5A5A;line-height:1.8;background:#FFF9F5;"
        "border-left:3px solid #5B9A8B;padding:12px 14px;margin:16px 0"
    ),
    "card": (
        "font-size:14px;color:#4A4A4A;line-height:1.7;background:#FFFFFF;"
        "border:1px solid #EADFD5;border-radius:12px;padding:16px;margin:16px 0"
    ),
    "strong": "font-weight:600;color:#2F2F2F",
    "list": "padding-left:20px;margin:0 0 12px;color:#4A4A4A;line-height:1.8",
    "hr": "border:none;border-top:1px solid #EADFD5;margin:20px 0",
    "cell": (
        "border:1px solid #EADFD5;padding:8px 6px;vertical-align:middle;"
        "font-size:14px;line-height:1.6;color:#4A4A4A;word-break:break-word"
    ),
    "table": "width:100%;table-layout:auto;border-collapse:collapse;margin:12px 0;word-break:break-word",
}

TAG_RE = re.compile(r"<(/?)([a-zA-Z][\w:-]*)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>", re.S)
ATTR_RE = re.compile(r"([\w:.-]+)(?:\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+)))?", re.S)
DANGEROUS_BLOCK_RE = re.compile(
    r"<(%s)\b[^>]*>.*?</\1\s*>" % "|".join(DANGEROUS_TAGS), re.I | re.S
)
DANGEROUS_VOID_RE = re.compile(r"<(%s)\b[^>]*/?>" % "|".join(DANGEROUS_TAGS), re.I | re.S)
PX_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(px|pt|em|rem)", re.I)
CELL_RE = re.compile(r"<td\b[^>]*>.*?</td>", re.I | re.S)
STYLE_ATTR_RE = re.compile(r"style=\"([^\"]*)\"", re.I)
EMPTY_BLOCK_RE = re.compile(r"<p\b[^>]*>(?:\s|<[^>]+>|&nbsp;)*</p>", re.I)


def _parse_attrs(raw):
    attrs = []
    for match in ATTR_RE.finditer(raw or ""):
        name = match.group(1).lower()
        value = match.group(2)
        if value is None:
            value = match.group(3)
        if value is None:
            value = match.group(4)
        attrs.append((name, "" if value is None else html.unescape(value)))
    return attrs


def _parse_style(value):
    props = {}
    for chunk in (value or "").split(";"):
        if ":" not in chunk:
            continue
        key, _, val = chunk.partition(":")
        key = key.strip().lower()
        val = val.strip()
        if key and val:
            props[key] = val
    return props


UNIT_TO_PX = {"px": 1.0, "pt": 4.0 / 3.0, "em": 16.0, "rem": 16.0}


def _font_px(props):
    """把 px / pt / em / rem 统一换算成逻辑像素。"""
    for key in ("font-size", "font_size"):
        raw = props.get(key)
        if raw:
            match = PX_RE.search(raw)
            if match:
                return float(match.group(1)) * UNIT_TO_PX.get(match.group(2).lower(), 1.0)
    return None


def _level_of(props, base_size=None):
    """字号档位。

    base_size 为本文档正文主字号：按相对比例分档，避免不同文档
    （12pt 正文 vs 21.5pt 正文）用同一套绝对阈值导致全部变标题。
    没有可参考的主字号时退回绝对阈值。
    """
    size = _font_px(props)
    if size is None:
        return "body"

    if base_size:
        if size >= base_size * 1.25:
            return "title"
        if size >= base_size * 1.18 and size >= 17:
            return "subtitle"
        if size <= base_size * 0.85 and "center" in (props.get("text-align") or ""):
            return "caption"
        return "body"

    if size >= 22:
        return "title"
    if size >= 18:
        return "subtitle"
    if size >= 13:
        return "body"
    if "center" in (props.get("text-align") or ""):
        return "caption"
    return "body"


def _block_kind(props, tag):
    """引用块 / 卡片块的识别；只对 section、div 生效，避免误伤行内元素。"""
    if tag not in ("section", "div"):
        return None
    # 先判卡片：卡片自带白底，若先判背景会被误认成引用块（破坏幂等）
    if props.get("border") or props.get("border-radius") or props.get("box-shadow"):
        return "card"
    if props.get("background") or props.get("background-color"):
        return "quote"
    return None


def _base_font_size(content):
    """本文档的正文主字号（按可见字符数加权，避免大量空壳/装饰标签带偏主字号）。

    只有一个有效字号时返回 None，退回绝对阈值，避免整篇被归成同一档。
    """
    char_counts = {}
    stack = []  # (tag_name, effective_size)
    cursor = 0

    for match in TAG_RE.finditer(content):
        if match.start() > cursor and stack:
            current_size = stack[-1][1]
            if current_size is not None:
                visible = re.sub(r"\s+", "", html.unescape(content[cursor:match.start()]))
                if visible:
                    char_counts[current_size] = char_counts.get(current_size, 0) + len(visible)
        cursor = match.end()

        closing, raw_name, raw_attrs, self_closing = match.groups()
        name = raw_name.lower()
        if closing:
            for idx in range(len(stack) - 1, -1, -1):
                if stack[idx][0] == name:
                    stack.pop(idx)
                    break
            continue

        if self_closing or name in VOID_TAGS:
            continue

        inherited = stack[-1][1] if stack else None
        style_size = None
        for key, value in _parse_attrs(raw_attrs):
            if key == "style":
                parsed_size = _font_px(_parse_style(value))
                # 忽略 0px / 1pt 等 Word/编辑器空白占位字号
                if parsed_size and parsed_size >= 10:
                    style_size = round(parsed_size, 1)
                break
        stack.append((name, style_size if style_size is not None else inherited))

    if len(char_counts) < 2:
        return None
    return max(char_counts, key=char_counts.get)


def _render_tag(name, attrs, self_closing):
    rendered = "".join(
        ' {0}="{1}"'.format(key, value.replace('"', "&quot;")) for key, value in attrs
    )
    closing = " /" if self_closing and name not in VOID_TAGS else ""
    return f"<{name}{rendered}{closing}>"


def _clean_tag(name, attrs, self_closing, base_size=None, preserve_outer_emphasis=False):
    props = {}
    kept = []
    image_src = None
    image_alt = ""

    for key, value in attrs:
        if key == "style":
            props = _parse_style(value)
            continue
        if key == "data-src":
            image_src = value
            continue
        if key == "src" and name == "img":
            image_src = image_src or value
            continue
        if name == "img" and key == "alt":
            image_alt = value
            continue
        if key in DROP_ATTRS or key.startswith(DROP_ATTR_PREFIXES):
            continue
        kept.append((key, value))

    if name == "img":
        if not image_src:
            return ""
        rendered = [("src", image_src)]
        if image_alt:
            rendered.append(("alt", image_alt))
        rendered.append(("style", IMG_STYLE))
        return _render_tag("img", rendered, True)

    if name in ("strong", "b"):
        kept.append(("style", PALETTE["strong"]))
        return _render_tag(name, kept, self_closing)

    if name in ("ul", "ol"):
        kept.append(("style", PALETTE["list"]))
        return _render_tag(name, kept, self_closing)

    if name == "table":
        kept.append(("style", PALETTE["table"]))
        return _render_tag(name, kept, self_closing)

    if name == "hr":
        return '<hr style="%s">' % PALETTE["hr"]

    # Word 导出的 <o:p> / <o:page> 只是包裹层，直接去掉
    if name in WORD_WRAPPER_TAGS or name.startswith(OFFICE_PREFIXES):
        return ""

    if name in ("td", "th"):
        style = PALETTE["cell"]
        background = props.get("background-color") or props.get("background")
        if background:
            style = f"{style};background:{background}"
        kept.append(("style", style))
        return _render_tag(name, kept, self_closing)

    if name in HEADING_LEVELS:
        kept.append(("style", PALETTE[HEADING_LEVELS[name]]))
        return _render_tag(name, kept, self_closing)

    # 行内 span/font：大字号走标题档；若显式声明正文字号且不在标题/加粗/表格内，
    # 显式输出正文样式以覆盖外层残留的大字号壳（例如 Word 21.5pt 包裹公众号 16px）
    if name in INLINE_TAGS:
        level = _level_of(props, base_size)
        if level == "title":
            kept.append(("style", PALETTE["title"]))
        elif level == "subtitle":
            kept.append(("style", PALETTE["subtitle"]))
        elif level == "body" and _font_px(props) is not None and not preserve_outer_emphasis:
            kept.append(("style", PALETTE["body_inline"]))
        return _render_tag(name, kept, self_closing)

    if name in BLOCK_TAGS:
        kind = _block_kind(props, name)
        if kind:
            kept.append(("style", PALETTE[kind]))
            return _render_tag(name, kept, self_closing)

        level = _level_of(props, base_size)
        style = PALETTE[level]
        align = (props.get("text-align") or "").strip().lower()
        if align in ("center", "right") and level != "caption":
            style = f"{style};text-align:{align}"
        kept.append(("style", style))
        return _render_tag(name, kept, self_closing)

    align = (props.get("text-align") or "").strip().lower()
    if align in ("center", "right"):
        kept.append(("style", f"text-align:{align}"))

    return _render_tag(name, kept, self_closing)


def _demote_long_headings(content, max_heading_chars=45):
    """把超长正文段（> max_heading_chars 字）误标成的 title/subtitle 样式回退为正文。

    典型场景：Word 导出的 21.5pt 正文段与公众号编辑器的 16px 壳混排时，
    按相对字号会把整段正文误升档成 22px 加粗标题；真正的小标题通常短于 45 字。
    显式 <h1>/<h2>/<h3> 不受影响；回退后保持幂等。
    """
    title_style = PALETTE["title"]
    subtitle_style = PALETTE["subtitle"]
    body_style = PALETTE["body"]

    stack = []
    replacements = []
    cursor = 0

    for match in TAG_RE.finditer(content):
        if stack and match.start() > cursor:
            visible = re.sub(r"\s+", "", html.unescape(content[cursor:match.start()]))
            stack[-1]["text_len"] += len(visible)
        cursor = match.end()

        closing, raw_name, raw_attrs, self_closing = match.groups()
        name = raw_name.lower()

        if closing:
            for idx in range(len(stack) - 1, -1, -1):
                if stack[idx]["name"] == name:
                    frame = stack.pop(idx)
                    # 把子元素可见字数累加回父元素
                    if stack:
                        stack[-1]["text_len"] += frame["text_len"]
                    if frame["kind"] and frame["text_len"] > max_heading_chars:
                        old_tag = content[frame["start"]:frame["end"]]
                        target_style = title_style if frame["kind"] == "title" else subtitle_style
                        if name in INLINE_TAGS:
                            new_tag = old_tag.replace(f' style="{target_style}"', "")
                        else:
                            new_tag = old_tag.replace(target_style, body_style, 1)
                        if new_tag != old_tag:
                            replacements.append((frame["start"], frame["end"], new_tag))
                    break
            continue

        if self_closing or name in VOID_TAGS:
            continue

        kind = None
        if name in INLINE_TAGS or name in BLOCK_TAGS:
            if f'style="{title_style}' in raw_attrs:
                kind = "title"
            elif f'style="{subtitle_style}' in raw_attrs:
                kind = "subtitle"

        stack.append({
            "name": name,
            "start": match.start(),
            "end": match.end(),
            "kind": kind,
            "text_len": 0,
        })

    if not replacements:
        return content

    out = content
    for start, end, new_tag in sorted(replacements, key=lambda item: item[0], reverse=True):
        out = out[:start] + new_tag + out[end:]
    return out


def normalize_article_html(content):
    """返回归一化后的 HTML；None/空串返回空串。"""
    if not content or not content.strip():
        return ""

    text = DANGEROUS_BLOCK_RE.sub("", content)
    text = DANGEROUS_VOID_RE.sub("", text)

    base_size = _base_font_size(content)
    open_tags = []
    emphasis_ancestors = {"h1", "h2", "h3", "strong", "b", "td", "th"}

    def replace(match):
        closing, name, raw_attrs, self_closing = match.groups()
        name = name.lower()
        if name in WORD_WRAPPER_TAGS or name.startswith(OFFICE_PREFIXES):
            return ""
        if closing:
            for idx in range(len(open_tags) - 1, -1, -1):
                if open_tags[idx] == name:
                    open_tags.pop(idx)
                    break
            return f"</{name}>"
        preserve_outer = any(tag in emphasis_ancestors for tag in open_tags)
        rendered = _clean_tag(
            name,
            _parse_attrs(raw_attrs),
            bool(self_closing),
            base_size,
            preserve_outer_emphasis=preserve_outer,
        )
        if not self_closing and name not in VOID_TAGS:
            open_tags.append(name)
        return rendered

    text = TAG_RE.sub(replace, text)
    text = _demote_long_headings(text)
    # 表格单元格里的段落不要再带外边距，否则行高被撑爆
    text = CELL_RE.sub(lambda m: m.group(0).replace("margin:0 0 12px", "margin:0"), text)
    # 清掉只剩空格的空段落（Word 导出常见）
    return EMPTY_BLOCK_RE.sub("", text)
