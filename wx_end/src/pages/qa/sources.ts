import type { ChatMessage, ChatSource } from '@/types/chat';

const PDF_PAGE_RE = /^pdf:([1-9]\d*)(?::|$)/i;
const TRAILING_REF_LINE_RE = /\n*(?:参考资料|参考文献)[：:]([^\n]*)$/;
const BOOK_TITLE_RE = /《([^》]+)》/g;
const BOLD_SEGMENT_RE = /\*\*([^*]+)\*\*/g;

export interface InlineTextSegment {
  text: string;
  bold: boolean;
}

export interface SourceDetail {
  title: string;
  locationText: string;
}

export interface ParsedAiMessageDisplay {
  paragraphs: InlineTextSegment[][];
  sources: ChatSource[];
}

function resolvePage(source: ChatSource): number | null {
  if (typeof source.page === 'number' && Number.isInteger(source.page) && source.page > 0) {
    return source.page;
  }
  const match = PDF_PAGE_RE.exec(source.locator || '');
  return match ? Number(match[1]) : null;
}

export function normalizeSources(raw?: ChatSource[]): ChatSource[] {
  if (!Array.isArray(raw) || raw.length === 0) {
    return [];
  }
  const seen = new Set<string>();
  const result: ChatSource[] = [];

  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const title = String(item.title || '').trim();
    if (!title) continue;

    const locator = String(item.locator || '').trim();
    const page = resolvePage({ ...item, title, locator });
    const dedupeKey = `${title}::${page ?? ''}`;
    if (seen.has(dedupeKey)) continue;
    seen.add(dedupeKey);

    result.push({
      id: item.id,
      title,
      locator: locator || undefined,
      page,
      score: typeof item.score === 'number' ? item.score : null,
    });
  }
  return result;
}

export function formatSourceDetail(source: ChatSource): SourceDetail {
  const title = `《${String(source.title || '').trim()}》`;
  const page = resolvePage(source);
  if (page !== null) {
    return { title, locationText: `第 ${page} 页` };
  }
  const locator = String(source.locator || '').trim().toLowerCase();
  if (locator.startsWith('image:')) {
    return { title, locationText: '图片资料' };
  }
  return { title, locationText: '知识库已审核文献' };
}

export function formatSourceLabel(source: ChatSource): string {
  const detail = formatSourceDetail(source);
  if (detail.locationText === '知识库已审核文献') {
    return detail.title;
  }
  return `${detail.title}${detail.locationText}`;
}

function parseBoldSegments(line: string): InlineTextSegment[] {
  const segments: InlineTextSegment[] = [];
  let lastIndex = 0;
  BOLD_SEGMENT_RE.lastIndex = 0;
  let match = BOLD_SEGMENT_RE.exec(line);
  while (match !== null) {
    if (match.index > lastIndex) {
      segments.push({ text: line.slice(lastIndex, match.index), bold: false });
    }
    segments.push({ text: match[1], bold: true });
    lastIndex = match.index + match[0].length;
    match = BOLD_SEGMENT_RE.exec(line);
  }
  if (lastIndex < line.length) {
    segments.push({ text: line.slice(lastIndex), bold: false });
  }
  return segments.length > 0 ? segments : [{ text: line, bold: false }];
}

function extractLegacySources(refTail: string): ChatSource[] {
  const titles: ChatSource[] = [];
  BOOK_TITLE_RE.lastIndex = 0;
  let match = BOOK_TITLE_RE.exec(refTail);
  while (match !== null) {
    const title = match[1].trim();
    if (title) {
      titles.push({ title, page: null });
    }
    match = BOOK_TITLE_RE.exec(refTail);
  }
  return normalizeSources(titles);
}

export function parseAiMessageDisplay(
  rawContent: string,
  apiSources?: ChatSource[],
): ParsedAiMessageDisplay {
  let body = (rawContent || '').replace(/\r\n/g, '\n').trim();
  let legacySources: ChatSource[] = [];

  const tailMatch = TRAILING_REF_LINE_RE.exec(body);
  if (tailMatch) {
    legacySources = extractLegacySources(tailMatch[1] || '');
    body = body.slice(0, tailMatch.index).trim();
  }

  const normalizedSources = normalizeSources(apiSources);
  const sources = normalizedSources.length > 0 ? normalizedSources : legacySources;

  const rawParagraphs = body
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean);

  const paragraphs = rawParagraphs.map(parseBoldSegments);
  return { paragraphs, sources };
}

export function attachSourcesToAiMessage<T extends ChatMessage>(
  aiMessage: T,
  sources?: ChatSource[],
): T {
  const normalized = normalizeSources(sources && sources.length > 0 ? sources : aiMessage.sources);
  if (normalized.length === 0) {
    return aiMessage;
  }
  return {
    ...aiMessage,
    sources: normalized,
  };
}
