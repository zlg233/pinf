import { expect, mock, test } from 'bun:test';

const get = mock(async () => ({
  data: {
    status: 'success',
    data: {
      hasProfile: true,
      plan: { id: 9, stageCode: 'S2', riskLevel: 'orange' },
      taskProgress: {
        dailyCompletedCount: 2,
        dailyTotalCount: 11,
        weeklyCompletedCount: 1,
        weeklyTotalCount: 5,
      },
    },
  },
}));

const post = mock(async () => ({
  data: {
    status: 'success',
    data: {
      log: { taskCode: 'S2-D01', completed: true },
      taskProgress: {
        dailyCompletedCount: 3,
        dailyTotalCount: 11,
        weeklyCompletedCount: 1,
        weeklyTotalCount: 5,
      },
    },
  },
}));

const put = mock(async () => ({
  data: {
    status: 'success',
    data: { hasProfile: true, profile: { babyId: 5, feedingMode: 'mixed' } },
  },
}));

mock.module('../src/services/api/client', () => ({ api: { get, post, put } }));

const {
  generateBabyCarePlan,
  getCurrentBabyCarePlan,
  saveBabyCareProfile,
  toggleCarePlanTask,
} = await import('../src/services/api/carePlan');
const {
  formatTaskCompletionLabel,
  getCarePlanTabs,
  getRiskBadgeMeta,
  getStageCapabilityOption,
  splitCarePlanPoints,
} = await import('../src/domain/carePlan/presenter');

test('护理计划 API 封装正确映射后端路由与参数', async () => {
  const current = await getCurrentBabyCarePlan(5, { auto: 1 });
  expect(get).toHaveBeenCalledWith('/babies/5/care-plans/current', { auto: 1 });
  expect(current.plan?.stageCode).toBe('S2');

  await saveBabyCareProfile(5, { birthWeightG: 1850, feedingMode: 'mixed' });
  expect(put).toHaveBeenCalledWith('/babies/5/care-profile', {
    birthWeightG: 1850,
    feedingMode: 'mixed',
  });

  const toggled = await toggleCarePlanTask(9, { taskCode: 'S2-D01', completed: true });
  expect(post).toHaveBeenCalledWith('/care-plans/9/tasks/toggle', {
    taskCode: 'S2-D01',
    completed: true,
  });
  expect(toggled.taskProgress.dailyCompletedCount).toBe(3);
});

test('风险徽章、打卡进度文案与阶段能力问题按矫正月龄准确匹配', () => {
  expect(getRiskBadgeMeta('red').tone).toBe('danger');
  expect(getRiskBadgeMeta('orange').label).toContain('48h');
  expect(getRiskBadgeMeta('green').tone).toBe('success');

  expect(
    formatTaskCompletionLabel({
      dailyPeriodKey: '2026-12-07',
      weeklyPeriodKey: '2026-W50',
      dailyCompletedCount: 3,
      dailyTotalCount: 10,
      weeklyCompletedCount: 2,
      weeklyTotalCount: 6,
      taskLogs: {},
    })
  ).toBe('今日打卡 3/10 · 本周 2/6');

  expect(getStageCapabilityOption(1)).toBeNull();
  expect(getStageCapabilityOption(3)?.key).toBe('can_feed_100ml_3h');
  expect(getStageCapabilityOption(7)?.key).toBe('can_sit_and_no_tongue_thrust');
  expect(getStageCapabilityOption(13)?.key).toBe('can_self_feed_3_meals');
});

test('生成护理计划接口使用长超时且禁用重试防止重复生成', async () => {
  await generateBabyCarePlan(5, { checkin: { wetDiapersPerDay: 7 } });
  expect(post).toHaveBeenCalledWith(
    '/babies/5/care-plans/generate',
    { checkin: { wetDiapersPerDay: 7 } },
    { timeout: 60000, retries: 0 },
  );
});

test('护理计划大段文案自动拆分为清晰短句要点并兼容已有换行列表', () => {
  const longWall =
    '宝宝矫正月龄约4月12天，处于S2节律建立期。每日参考总奶量384–480 mL，频次5–6次/日；请记录每次实际奶量和全天总量，不自行调整强化剂。本周可继续由按需喂养向定时+按需过渡，喂前换尿布、喂后直立20分钟。矫正4–6月龄可评估辅食准备信号（抬头稳、扶坐、挺舌反射消失），是否添加请随访医生确认。';
  const points = splitCarePlanPoints(longWall);
  expect(points.length).toBeGreaterThanOrEqual(3);
  expect(points.length).toBeLessThanOrEqual(5);
  expect(points.join('')).toContain('384–480 mL');
  expect(points.some((p) => p.includes('抬头稳、扶坐'))).toBe(true);

  const bulleted = '1. 每日总奶量 384–480 mL\n- 喂后竖抱拍嗝 20 分钟\n• 观察呛奶与排尿次数';
  expect(splitCarePlanPoints(bulleted)).toEqual([
    '每日总奶量 384–480 mL',
    '喂后竖抱拍嗝 20 分钟',
    '观察呛奶与排尿次数',
  ]);
});

test('护理计划 4-Tab 元数据默认今日打卡置顶并准确反映进度与 AI 标识', () => {
  const tabs = getCarePlanTabs(
    {
      dailyPeriodKey: '2026-12-09',
      weeklyPeriodKey: '2026-W50',
      dailyCompletedCount: 6,
      dailyTotalCount: 9,
      weeklyCompletedCount: 1,
      weeklyTotalCount: 5,
      taskLogs: {},
    },
    true,
  );
  expect(tabs.map((t) => t.key)).toEqual(['daily', 'focus', 'weekly', 'columns']);
  expect(tabs[0]).toEqual({ key: 'daily', label: '今日打卡', badge: '6/9' });
  expect(tabs[1]).toEqual({ key: 'focus', label: '本周重点', badge: 'AI 5项' });
  expect(tabs[2]).toEqual({ key: 'weekly', label: '本周任务', badge: '1/5' });
  expect(tabs[3]).toEqual({ key: 'columns', label: '阶段标准', badge: '7项' });
});
