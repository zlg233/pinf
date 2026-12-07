import { expect, test } from 'bun:test';

test('参考来源去重、清洗空标题并格式化为易读标签', async () => {
  const { formatSourceLabel, normalizeSources } = await import('../src/pages/qa/sources');

  const cleaned = normalizeSources([
    { id: '1', title: ' 早产儿随访规范 ', locator: 'pdf:5', page: 5, score: 0.85 },
    { id: '2', title: '早产儿随访规范', locator: 'pdf:5', page: 5, score: 0.81 },
    { id: '3', title: '母乳喂养指导', locator: 'pdf:12:lines:1-8', page: null, score: 0.78 },
    { id: '4', title: '拍背排痰示意图', locator: 'image:1', page: null, score: 0.72 },
    { id: '5', title: '   ', locator: 'pdf:1', page: 1, score: 0.6 },
  ]);

  expect(cleaned).toHaveLength(3);
  expect(formatSourceLabel(cleaned[0])).toBe('《早产儿随访规范》第 5 页');
  expect(formatSourceLabel(cleaned[1])).toBe('《母乳喂养指导》第 12 页');
  expect(formatSourceLabel(cleaned[2])).toBe('《拍背排痰示意图》图片资料');
});

test('无页码和无特殊定位时只展示书名号标题', async () => {
  const { formatSourceLabel } = await import('../src/pages/qa/sources');

  expect(formatSourceLabel({ title: '新生儿黄疸手册', locator: 'md:section:2', page: null })).toBe(
    '《新生儿黄疸手册》',
  );
});

test('将后端返回的 sources 合并到 AI 消息对象上', async () => {
  const { attachSourcesToAiMessage } = await import('../src/pages/qa/sources');

  const aiMsg = {
    id: 10,
    messageId: 'ai-1',
    role: 'ai' as const,
    content: '建议出院后 1-2 周复查。',
    timestamp: 1700000000000,
    status: 'sent' as const,
  };

  const withSources = attachSourcesToAiMessage(aiMsg, [
    { id: 'c1', title: '早产儿随访规范', locator: 'pdf:5', page: 5, score: 0.82 },
  ]);

  expect(withSources.sources).toHaveLength(1);
  expect(withSources.sources?.[0].title).toBe('早产儿随访规范');

  const withoutSources = attachSourcesToAiMessage(aiMsg, []);
  expect(withoutSources.sources).toBeUndefined();
});
