import type { ChatMessage, ChatSource } from '@/types/chat';

const PDF_PAGE_RE = /^pdf:([1-9]\d*)(?::|$)/i;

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
    const dedupeKey = `${title}::${page ?? locator}`;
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

export function formatSourceLabel(source: ChatSource): string {
  const title = String(source.title || '').trim();
  const page = resolvePage(source);
  if (page !== null) {
    return `《${title}》第 ${page} 页`;
  }
  const locator = String(source.locator || '').trim().toLowerCase();
  if (locator.startsWith('image:')) {
    return `《${title}》图片资料`;
  }
  return `《${title}》`;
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
