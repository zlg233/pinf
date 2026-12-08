import { expect, mock, test } from 'bun:test';

const post = mock(async () => ({
  data: {
    status: 'success',
    data: {
      userMessage: { id: 1, role: 'user', content: '宝宝吃奶慢怎么办', createdAt: '2026-12-09T00:00:00Z' },
      aiMessage: { id: 2, role: 'assistant', content: '建议观察单次时长', createdAt: '2026-12-09T00:00:18Z' },
      sources: [],
    },
  },
}));

mock.module('../src/services/api/client', () => ({
  api: {
    get: mock(async () => ({ data: {} })),
    delete: mock(async () => ({ data: {} })),
    post,
  },
}));

const chatApi = await import('../src/services/api/chat');

test('RAG 问答接口必须配置长超时并关闭自动重试防止重复提问', async () => {
  const payload = { content: '宝宝吃奶慢怎么办', babyId: 10 };
  const res = await chatApi.sendChatMessage(payload);

  expect(post).toHaveBeenCalledWith('/chat/send', payload, {
    timeout: 90000,
    retries: 0,
  });
  expect(res.aiMessage.id).toBe(2);
});
