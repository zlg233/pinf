import { beforeEach, describe, expect, mock, test } from 'bun:test';

const memoryStorage = new Map<string, string>();
let mockedBabies: Array<{ id: number; name: string; gender: '男' | '女'; birthday: string }> = [];

mock.module('@tarojs/taro', () => ({
  default: {
    getStorage: mock(async ({ key }: { key: string }) => {
      if (!memoryStorage.has(key)) {
        throw new Error('not found');
      }
      return { data: memoryStorage.get(key) };
    }),
    setStorage: mock(async ({ key, data }: { key: string; data: string }) => {
      memoryStorage.set(key, data);
    }),
    removeStorage: mock(async ({ key }: { key: string }) => {
      memoryStorage.delete(key);
    }),
  },
}));

mock.module('../src/services/api/baby', () => ({
  getBabies: mock(async () => mockedBabies),
  createBaby: mock(async () => {
    throw new Error('not implemented');
  }),
  updateBaby: mock(async () => {
    throw new Error('not implemented');
  }),
  deleteBaby: mock(async () => undefined),
}));

const { useBabyStore } = await import('../src/store/babyStore');
const { useGrowthStore } = await import('../src/store/growthStore');
const { useAppointmentStore } = await import('../src/store/appointmentStore');
const { useAuthStore } = await import('../src/store/index');

describe('跨账号切换与退出登录的数据隔离', () => {
  beforeEach(() => {
    memoryStorage.clear();
    mockedBabies = [];
    useBabyStore.setState({ babies: [], currentBaby: null, isLoading: false, error: null });
    useGrowthStore.setState({ records: {}, loading: false, error: null });
    useAppointmentStore.setState({ appointments: [], loading: false, error: null });
    useAuthStore.setState({
      user: null,
      token: null,
      isLoading: false,
      isAuthenticated: false,
      needSetPassword: false,
    });
  });

  test('fetchBabies 发现旧账号的 currentBaby 不在新列表中时自动切换为新账号首个宝宝', async () => {
    useBabyStore.setState({
      babies: [{ id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' }],
      currentBaby: { id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' },
    });
    mockedBabies = [{ id: 10, name: '小糯米', gender: '男', birthday: '2026-07-20' }];

    await useBabyStore.getState().fetchBabies();

    expect(useBabyStore.getState().currentBaby?.id).toBe(10);
    expect(useBabyStore.getState().currentBaby?.name).toBe('小糯米');
  });

  test('fetchBabies 在新账号没有宝宝时清空旧的 currentBaby', async () => {
    useBabyStore.setState({
      babies: [{ id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' }],
      currentBaby: { id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' },
    });
    mockedBabies = [];

    await useBabyStore.getState().fetchBabies();

    expect(useBabyStore.getState().currentBaby).toBeNull();
  });

  test('logout 清空宝宝、成长记录、预约和本地缓存避免串号', async () => {
    memoryStorage.set('babies.list', JSON.stringify([{ id: 1, name: '旧账号宝宝' }]));
    memoryStorage.set('babies.currentId', '1');
    useBabyStore.setState({
      babies: [{ id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' }],
      currentBaby: { id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' },
    });
    useGrowthStore.setState({
      records: { 1: [{ id: 99, babyId: 1, metric: 'weight', value: 3.2, recordedAt: '2026-09-01' }] as any },
    });
    useAppointmentStore.setState({
      appointments: [{ id: 7, clinic: '旧医院' }] as any,
    });

    await useAuthStore.getState().logout();

    expect(useBabyStore.getState().babies).toEqual([]);
    expect(useBabyStore.getState().currentBaby).toBeNull();
    expect(useGrowthStore.getState().records).toEqual({});
    expect(useAppointmentStore.getState().appointments).toEqual([]);
    expect(memoryStorage.has('babies.list')).toBe(false);
    expect(memoryStorage.has('babies.currentId')).toBe(false);
  });

  test('login 切换账号时立即清空上一个账号的内存与本地业务数据', async () => {
    memoryStorage.set('babies.list', JSON.stringify([{ id: 1, name: '旧账号宝宝' }]));
    memoryStorage.set('babies.currentId', '1');
    useBabyStore.setState({
      babies: [{ id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' }],
      currentBaby: { id: 1, name: '旧账号宝宝', gender: '女', birthday: '2026-01-01' },
    });

    await useAuthStore.getState().login(
      { id: '32', phone: '13200000000', name: '小糯米妈妈' },
      'new-jwt-token',
      false,
    );

    expect(useBabyStore.getState().babies).toEqual([]);
    expect(useBabyStore.getState().currentBaby).toBeNull();
    expect(memoryStorage.has('babies.currentId')).toBe(false);
  });
});
