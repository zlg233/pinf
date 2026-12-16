/**
 * 文章富文本安全清洗与分段工具：
 * 1. 不反转义 &lt; / &gt;，避免服务端已转义文本被还原为可执行/可注入 HTML 标签
 * 2. 微信懒加载 data-src -> src，且仅放行 http(s) 图片协议
 * 3. 图片自适应宽度，移除固定像素尺寸
 * 4. 拆出非表格正文图片供原生 <Image lazyLoad /> + 点击全屏预览使用
 */

export type ArticleContentSegment =
  | { type: 'html'; html: string }
  | { type: 'image'; src: string };

const decodeBasicEntities = (value: string): string =>
  value
    .replace(/&amp;/gi, '&')
    .replace(/&quot;/gi, '"')
    .replace(/&#34;/g, '"')
    .replace(/&#39;/g, "'");

const extractSafeImgSrc = (tag: string): string | null => {
  const match =
    tag.match(/\bsrc\s*=\s*"([^"]+)"/i) || tag.match(/\bsrc\s*=\s*'([^']+)'/i);
  if (!match) return null;
  const src = decodeBasicEntities(match[1].trim());
  if (!/^https?:\/\//i.test(src)) {
    return null;
  }
  return src;
};

export const cleanArticleHtml = (content: string): string => {
  if (!content) return '';

  const decoded = content
    .replace(/&quot;/g, '"')
    .replace(/&#34;/g, '"')
    .replace(/&#39;/g, "'");

  return decoded
    .replace(/\bdata-src\b/gi, 'src')
    .replace(/<img\b[^>]*>/gi, (tag) => {
      const match =
        tag.match(/\bsrc\s*=\s*"([^"]+)"/i) || tag.match(/\bsrc\s*=\s*'([^']+)'/i);
      if (!match) return '';
      const src = match[1].trim();
      if (!/^https?:\/\//i.test(src)) {
        return '';
      }
      const safeSrc = src.replace(/"/g, '&quot;');
      return `<img src="${safeSrc}" style="display:block;width:100%;height:auto;margin:8px 0;border-radius:8px">`;
    });
};

const MEANINGFUL_MEDIA_OR_TABLE_RE = /<(?:hr|table|video|audio)\b/i;
const LEADING_EMPTY_CLOSING_RE =
  /^(?:<\/(?:p|section|div|span|strong|em|b|i|figure|figcaption|blockquote|center)\s*>|<br\s*\/?>|\s|&nbsp;|&#160;)+/i;
const TRAILING_EMPTY_OPENING_RE =
  /(?:<(?:p|section|div|span|strong|em|b|i|figure|figcaption|blockquote|center)\b[^>]*>|<br\s*\/?>|\s|&nbsp;|&#160;)+$/i;

const hasMeaningfulHtmlContent = (fragment: string): boolean => {
  if (!fragment) return false;
  if (MEANINGFUL_MEDIA_OR_TABLE_RE.test(fragment)) {
    return true;
  }
  const textOnly = fragment
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;|&#160;/gi, ' ')
    .trim();
  return textOnly.length > 0;
};

const pushHtmlSegment = (
  segments: ArticleContentSegment[],
  rawHtml: string,
  stripLeadingClosing: boolean,
  stripTrailingOpening: boolean
) => {
  let html = rawHtml;
  if (stripLeadingClosing) {
    html = html.replace(LEADING_EMPTY_CLOSING_RE, '');
  }
  if (stripTrailingOpening) {
    html = html.replace(TRAILING_EMPTY_OPENING_RE, '');
  }
  html = html.trim();
  if (hasMeaningfulHtmlContent(html)) {
    segments.push({ type: 'html', html });
  }
};

const TAG_SCAN_RE = /<\/?([a-zA-Z][\w:-]*)\b[^>]*\/?>/g;

export const parseArticleSegments = (content: string): ArticleContentSegment[] => {
  const cleaned = cleanArticleHtml(content);
  if (!cleaned) return [];

  const segments: ArticleContentSegment[] = [];
  let tableDepth = 0;
  let cursor = 0;
  let seenExtractedImage = false;

  TAG_SCAN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = TAG_SCAN_RE.exec(cleaned)) !== null) {
    const tagText = match[0];
    const tagName = match[1].toLowerCase();
    const isClosing = tagText.startsWith('</');

    if (tagName === 'table') {
      if (isClosing) {
        tableDepth = Math.max(0, tableDepth - 1);
      } else if (!tagText.endsWith('/>')) {
        tableDepth += 1;
      }
      continue;
    }

    if (tagName === 'img' && tableDepth === 0) {
      const src = extractSafeImgSrc(tagText);
      if (!src) {
        continue;
      }
      const before = cleaned.slice(cursor, match.index);
      pushHtmlSegment(segments, before, seenExtractedImage, true);
      segments.push({ type: 'image', src });
      cursor = match.index + tagText.length;
      seenExtractedImage = true;
    }
  }

  if (cursor < cleaned.length) {
    pushHtmlSegment(segments, cleaned.slice(cursor), seenExtractedImage, false);
  }

  return segments;
};

export const extractArticleImageUrls = (
  segments: ArticleContentSegment[]
): string[] =>
  segments
    .filter((segment): segment is Extract<ArticleContentSegment, { type: 'image' }> => segment.type === 'image')
    .map((segment) => segment.src);
