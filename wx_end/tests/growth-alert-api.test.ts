import { beforeEach, expect, mock, test } from 'bun:test';

const get = mock(async (url: string) => ({
  data: {
    status: 'success',
    data: url.endsWith('/growth/alert')
      ? {
          alert: {
            level: 'orange',
            levelLabel: '橙色预警',
            color: '#E8823A',
            confidence: 'high',
            reasons: [{ code: 'VELOCITY_DEFICIT', level: 'orange', title: '体重增速不足' }],
            dataNotes: [],
            triggeredCodes: ['VELOCITY_DEFICIT'],
          },
          risk: { level: 'watch', label: '关注', color: '#E8B23A', score: 4, breakdown: { growth: 4, feeding: 0, development: 0 }, matchedRule: 'W1_单项或双项异常', explanation: '单项生长信号异常', growthAlertLevel: 'orange' },
          standard: { standard: 'who', standardLabel: 'WHO 儿童生长标准', axis: 'corrected', axisUnit: 'month', axisLabel: '矫正月龄（月）', note: '早产儿按矫正月龄' },
          actions: [{ actor: 'family', priority: 'medium', text: '两周内复测体重' }],
        }
      : {
          profile: { isPremature: true, gestationalWeeks: 30, gestationalWeeksEstimated: false, actualMonths: 4.7, correctedMonths: 4.63, pmaWeeks: 50.6 },
          standard: { standard: 'who', standardLabel: 'WHO 儿童生长标准', axis: 'corrected', axisUnit: 'month', axisLabel: '矫正月龄（月）', note: '早产儿按矫正月龄' },
          cleaning: { rawRecords: 9, keptRecords: 9, droppedRecords: 0, byMetric: { weight: 4, height: 3, head: 2 }, convertedRecords: 3, issueCount: 0 },
          metrics: {
            weight: { label: '体重', unit: 'kg', count: 4, latest: { x: 4.64, value: 6.85, z: 0.05, percentile: 51.9, band: '正常', bandColor: 'green', recordedAt: '2026-11-28' }, series: [{ x: 0.8, value: 3.95, z: 0.07, date: '2026-08-03', usable: true, flags: [] }], zSeries: [0.07], trend: '平稳' },
            height: { label: '身长/身高', unit: 'cm', count: 3, latest: null, series: [], zSeries: [], trend: '平稳' },
            head: { label: '头围', unit: 'cm', count: 2, latest: null, series: [], zSeries: [], trend: '平稳' },
          },
          coverage: { standard: 'who', axisUnit: 'month', ranges: { weight: { label: '体重', min: 0, max: 36, unit: '月', rangeText: '0~36 月' } }, byMetric: { weight: { total: 4, covered: 4, outOfCoverage: 0, outOfCoverageDates: [] } }, warnings: [], partial: false },
          alert: { level: 'red', levelLabel: '红色预警', color: '#D94A4A', confidence: 'high', reasons: [], dataNotes: [], triggeredCodes: ['Z_SEVERE_LOW'] },
          forecast: { weight: { metric: 'weight', metricLabel: '体重', horizonWeeks: 4, method: 'theil_sen_damped', currentZ: 0.05, currentValue: 6.85, slopePerWeek: -0.0015, r2: 0, residualSd: 0.09, trendLabel: '平稳', verdict: '未来 4 周体重预计维持原有通道，趋势平稳', points: [], notes: [] }, height: null, head: null },
          risk: { level: 'high', label: '高风险', color: '#D94A4A', score: 8, breakdown: { growth: 8, feeding: 0, development: 0 }, matchedRule: 'G1_生长红色预警', explanation: '按高危儿管理', growthAlertLevel: 'red' },
          actions: [{ actor: 'family', priority: 'high', text: '48 小时内就诊' }],
          narrative: {
            headline: '当前生长评估：红色预警',
            summary: '体重 Z=0.05（第51.9百分位）',
            familyTips: ['48 小时内就诊'],
            nurseNote: '按高危儿管理',
            watchPoints: ['体重增速是否持续低于同龄期望'],
            source: 'template',
          },
          generatedAt: '2026-12-01T10:00:00Z',
          rulesVersion: 'growth-alert/r1',
        },
  },
}));

mock.module('../src/services/api/client', () => ({ api: { get } }));

const { fetchGrowthAlert, fetchGrowthAssessment } = await import('../src/services/api/growth');
const { LEVEL_COLOR, LEVEL_LABEL, worstLevel, levelColor, zBand } = await import(
  '../src/domain/growthCurve/growthMetrics'
);

beforeEach(() => {
  get.mockClear();
});

test('完整评估走 GET 并用查询参数传选项，避免前端拼请求体', async () => {
  const result = await fetchGrowthAssessment(7, { withNarrative: true, horizonWeeks: 8 });
  expect(get).toHaveBeenCalledWith('/babies/7/growth/assessment', {
    withNarrative: 1,
    horizonWeeks: 8,
    useStoredContext: 1,
  });
  expect(result.alert.level).toBe('red');
  expect(result.metrics.weight.latest?.percentile).toBeCloseTo(51.9, 1);
  expect(result.narrative?.source).toBe('template');
  expect(result.narrative?.summary).toContain('Z=0.05');
  expect(result.rulesVersion).toBe('growth-alert/r1');
});

test('默认不生成解读、预测 4 周，减少首屏等待', async () => {
  await fetchGrowthAssessment(7);
  expect(get).toHaveBeenCalledWith('/babies/7/growth/assessment', {
    withNarrative: 0,
    horizonWeeks: 4,
    useStoredContext: 1,
  });
});

test('显式关闭服务端上下文时不读喂养日记', async () => {
  await fetchGrowthAssessment(7, { useStoredContext: false });
  expect(get).toHaveBeenCalledWith('/babies/7/growth/assessment', {
    withNarrative: 0,
    horizonWeeks: 4,
    useStoredContext: 0,
  });
});

test('轻量预警接口只取等级与动作，供列表页和色卡使用', async () => {
  const summary = await fetchGrowthAlert(7);
  expect(get).toHaveBeenCalledWith('/babies/7/growth/alert');
  expect(summary.alert.level).toBe('orange');
  expect(summary.risk.label).toBe('关注');
  expect(summary.actions[0].text).toContain('复测');
});

test('等级汇总取最严重的一项，不因后面的正常值覆盖前面的异常', () => {
  expect(worstLevel(['green', 'yellow', 'red', 'orange'])).toBe('red');
  expect(worstLevel(['green', 'yellow'])).toBe('yellow');
  expect(worstLevel([])).toBe('green');
});

test('色卡与后端 rules.py 的 LEVEL_COLOR 完全一致，避免首屏与接口结果颜色跳动', () => {
  // 后端取值见 backend/services/growth/rules.py
  expect(LEVEL_COLOR).toEqual({
    green: '#2E9E5B',
    yellow: '#E8B23A',
    orange: '#E8823A',
    red: '#D94A4A',
  });
  expect(levelColor('red')).toBe('#D94A4A');
  expect(LEVEL_LABEL.red).toBe('红色预警');
});

test('Z 分数分级切点与后端 WS/T 423 口径一致', () => {
  expect(zBand(0).level).toBe('green');
  expect(zBand(-1.2).level).toBe('yellow');
  expect(zBand(-2.4).level).toBe('orange');
  expect(zBand(-3.2).level).toBe('red');
  expect(zBand(2.4).level).toBe('yellow');
});
