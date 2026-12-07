import { expect, test } from 'bun:test';

test('同文档无页码命中合并去重，不同页码保留各自条目', async () => {
  const { formatSourceDetail, normalizeSources } = await import('../src/pages/qa/sources');

  const cleaned = normalizeSources([
    { id: '1', title: ' 早产临床防治指南_2024版 ', locator: 'md:section:1', page: null, score: 0.85 },
    { id: '2', title: '早产临床防治指南_2024版', locator: 'md:section:2', page: null, score: 0.81 },
    { id: '3', title: '母乳喂养指导', locator: 'pdf:5', page: 5, score: 0.78 },
    { id: '4', title: '母乳喂养指导', locator: 'pdf:12:lines:1-8', page: null, score: 0.75 },
    { id: '5', title: '拍背排痰示意图', locator: 'image:1', page: null, score: 0.72 },
    { id: '6', title: '   ', locator: 'pdf:1', page: 1, score: 0.6 },
  ]);

  expect(cleaned).toHaveLength(4);
  expect(formatSourceDetail(cleaned[0])).toEqual({
    title: '《早产临床防治指南_2024版》',
    locationText: '知识库已审核文献',
  });
  expect(formatSourceDetail(cleaned[1])).toEqual({
    title: '《母乳喂养指导》',
    locationText: '第 5 页',
  });
  expect(formatSourceDetail(cleaned[2])).toEqual({
    title: '《母乳喂养指导》',
    locationText: '第 12 页',
  });
  expect(formatSourceDetail(cleaned[3])).toEqual({
    title: '《拍背排痰示意图》',
    locationText: '图片资料',
  });
});

test('解析 AI 正文：去除历史末尾参考资料行、压缩空行并解析 **加粗** 片段', async () => {
  const { parseAiMessageDisplay } = await import('../src/pages/qa/sources');

  const raw = [
    '依据现有资料，注意点如下：',
    '',
    '',
    '1. **重视体温管理**：早产儿出生后需保持温暖。',
    '',
    '',
    '参考资料：《早产临床防治指南_2024版》《关于印发早产儿保健工作规范的通知》',
  ].join('\n');

  const parsed = parseAiMessageDisplay(raw, [
    { id: 'c1', title: '早产临床防治指南_2024版', locator: 'pdf:3', page: 3, score: 0.9 },
  ]);

  expect(parsed.paragraphs).toHaveLength(2);
  expect(parsed.paragraphs[0]).toEqual([{ text: '依据现有资料，注意点如下：', bold: false }]);
  expect(parsed.paragraphs[1]).toEqual([
    { text: '1. ', bold: false },
    { text: '重视体温管理', bold: true },
    { text: '：早产儿出生后需保持温暖。', bold: false },
  ]);
  expect(parsed.sources).toHaveLength(1);
  expect(parsed.sources[0].page).toBe(3);
});

test('历史消息缺少结构化 sources 时自动从旧末尾参考资料行兜底提取', async () => {
  const { parseAiMessageDisplay } = await import('../src/pages/qa/sources');

  const raw = '建议及时复查。\n\n参考资料：《规范A》《规范B》';
  const parsed = parseAiMessageDisplay(raw, []);

  expect(parsed.paragraphs).toEqual([[{ text: '建议及时复查。', bold: false }]]);
  expect(parsed.sources.map((s) => s.title)).toEqual(['规范A', '规范B']);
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
});
