import { beforeEach, expect, mock, test } from 'bun:test';

const cachedStore = new Map<string, any>();

const get = mock(async (url: string, params?: any) => {
  if (url === '/content/articles') {
    return {
      data: {
        status: 'success',
        data: [{ id: 1, title: '母乳喂养指南' }],
        pagination: { page: params?.page ?? 1, perPage: 8, total: 1, pages: 1, hasNext: false, hasPrev: false },
      },
    };
  }
  if (url === '/content/videos') {
    return {
      data: {
        status: 'success',
        data: [{ id: 101, title: '拍嗝教学视频' }],
        pagination: { page: params?.page ?? 1, perPage: 8, total: 1, pages: 1, hasNext: false, hasPrev: false },
      },
    };
  }
  return {
    data: {
      status: 'success',
      data: { id: 42, title: '素材视频', playUrl: 'https://mpvideo.qpic.cn/video.mp4' },
    },
  };
});

mock.module('../src/services/api/client', () => ({ api: { get } }));
mock.module('@/utils/storage', () => ({
  getCacheWithExpiry: mock(async (key: string) => cachedStore.get(key) ?? null),
  setCacheWithExpiry: mock(async (key: string, data: any) => {
    cachedStore.set(key, data);
  }),
}));

const { getVideoDetail, listArticles, listVideos } = await import('../src/services/api/content');

beforeEach(() => {
  get.mockClear();
  cachedStore.clear();
});

test('视频详情请求播放地址且返回原始详情数据', async () => {
  const detail = await getVideoDetail(42);

  expect(get).toHaveBeenCalledWith('/content/videos/42', { include_play_url: 1 });
  expect(detail.playUrl).toBe('https://mpvideo.qpic.cn/video.mp4');
});

test('listVideos 与 listArticles 每次调用直连后端，不被 1 小时本地缓存拦截刷新', async () => {
  const v1 = await listVideos({ page: 1, per_page: 8 });
  const v2 = await listVideos({ page: 1, per_page: 8 });
  const a1 = await listArticles({ page: 1, per_page: 8 });
  const a2 = await listArticles({ page: 1, per_page: 8 });

  expect(v1.data[0].id).toBe(101);
  expect(v2.data[0].id).toBe(101);
  expect(a1.data[0].id).toBe(1);
  expect(a2.data[0].id).toBe(1);
  expect(get).toHaveBeenCalledTimes(4);
});
