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
  getCurrentBabyCarePlan,
  saveBabyCareProfile,
  toggleCarePlanTask,
} = await import('../src/services/api/carePlan');
const {
  formatTaskCompletionLabel,
  getRiskBadgeMeta,
  getStageCapabilityOption,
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
