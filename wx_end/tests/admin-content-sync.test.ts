import { expect, mock, test } from 'bun:test';

const post = mock(async () => ({
  data: {
    status: 'success',
    message: '同步完成：文章新增 2、更新 0；视频新增 1、更新 0',
    data: {
      scope: 'all',
      articles: { ok: true, created: 2, updated: 0, skipped: 0 },
      videos: { ok: true, created: 1, updated: 0, skipped: 0 },
    },
  },
}));

mock.module('../src/services/api/client', () => ({
  api: {
    get: mock(async () => ({ data: {} })),
    patch: mock(async () => ({ data: {} })),
    post,
  },
}));

const adminApi = await import('../src/services/api/admin-content');

test('管理员触发公众号文章和视频立即同步调用专属接口且不自动重试', async () => {
  const res = await adminApi.syncAdminWechatContent({ scope: 'all', force_full: false });

  expect(post).toHaveBeenCalledWith(
    '/admin/content/sync',
    { scope: 'all', force_full: false },
    { timeout: 60000, retries: 0 },
  );
  expect(res.data.articles?.created).toBe(2);
  expect(res.data.videos?.created).toBe(1);
});
