import { beforeEach, describe, expect, mock, test } from 'bun:test';
import type { GrowthAssessment, GrowthRecord } from '../src/types/growth';

const makeAssessment = (overrides: Partial<GrowthAssessment> = {}): GrowthAssessment => ({
  profile: {
    isPremature: true,
    gestationalWeeks: 30,
    gestationalWeeksEstimated: false,
    actualMonths: 5.5,
    correctedMonths: 3.2,
    pmaWeeks: 54.0,
  },
  standard: {
    standard: 'who',
    standardLabel: 'WHO 儿童生长标准',
    axis: 'corrected',
    axisUnit: 'month',
    axisLabel: '矫正月龄（月）',
    note: '早产儿 · 按矫正月龄评估',
    fallback: {
      from: 'fenton',
      reason: '内置 Fenton LMS 参数未通过锚点自检，已自动降级为 WHO + 矫正月龄',
    },
  },
  cleaning: {
    rawRecords: 4,
    keptRecords: 4,
    droppedRecords: 0,
    byMetric: { weight: 4, height: 3, head: 2 },
    convertedRecords: 1,
    issueCount: 0,
  },
  metrics: {
    weight: {
      label: '体重',
      unit: 'kg',
      count: 4,
      latest: {
        x: 3.2,
        value: 5.05,
        z: -2.1,
        percentile: 1.8,
        band: '偏低',
        bandColor: '#E8823A',
        recordedAt: '2026-11-28',
      },
      series: [],
      zSeries: [-1.1, -1.5, -1.8, -2.1],
      trend: '下降',
    },
    height: {
      label: '身长/身高',
      unit: 'cm',
      count: 3,
      latest: {
        x: 3.2,
        value: 60.2,
        z: -0.4,
        percentile: 34.5,
        band: '正常',
        bandColor: '#2E9E5B',
        recordedAt: '2026-11-28',
      },
      series: [],
      zSeries: [-0.2, -0.3, -0.4],
      trend: '平稳',
    },
    head: {
      label: '头围',
      unit: 'cm',
      count: 2,
      latest: {
        x: 3.2,
        value: 39.8,
        z: -0.3,
        percentile: 38.2,
        band: '正常',
        bandColor: '#2E9E5B',
        recordedAt: '2026-11-28',
      },
      series: [],
      zSeries: [-0.2, -0.3],
      trend: '数据不足',
    },
  },
  coverage: {
    standard: 'who',
    axisUnit: 'month',
    ranges: {},
    byMetric: {},
    warnings: ['身高有 1 条记录超出标准覆盖范围，未参与 Z 分数与分级判定'],
    partial: true,
  },
  alert: {
    level: 'orange',
    levelLabel: '橙色预警',
    color: '#E8823A',
    confidence: 'high',
    reasons: [
      {
        code: 'VELOCITY_DEFICIT',
        level: 'orange',
        levelLabel: '橙色预警',
        metric: 'weight',
        metricLabel: '体重',
        title: '体重增速不足',
        detail: '近 28 天日均增重不足期望 60%',
      },
      {
        code: 'Z_MODERATE_LOW',
        level: 'orange',
        levelLabel: '橙色预警',
        metric: 'weight',
        metricLabel: '体重',
        title: '体重中度低下',
        detail: '当前 Z=-2.10',
      },
      {
        code: 'CENTILE_CROSSING',
        level: 'yellow',
        levelLabel: '黄色预警',
        metric: 'weight',
        metricLabel: '体重',
        title: '体重跨百分位线下滑',
        detail: '相邻两次 ΔZ=-0.70',
      },
      {
        code: 'FORECAST_DECLINE',
        level: 'yellow',
        levelLabel: '黄色预警',
        metric: 'weight',
        metricLabel: '体重',
        title: '预测未来继续下滑',
        detail: '未来 4 周预计下降',
      },
    ],
    dataNotes: [],
    triggeredCodes: ['VELOCITY_DEFICIT', 'Z_MODERATE_LOW', 'CENTILE_CROSSING', 'FORECAST_DECLINE'],
  },
  forecast: {
    weight: {
      metric: 'weight',
      metricLabel: '体重',
      horizonWeeks: 4,
      method: 'theil_sen_damped',
      currentZ: -2.1,
      currentValue: 5.05,
      slopePerWeek: -0.09,
      r2: 0.88,
      residualSd: 0.12,
      trendLabel: '下降',
      verdict: '未来 4 周体重增长趋势可能下降',
      points: [
        { week: 1, x: 3.43, z: -2.18, zLow: -2.35, zHigh: -2.01, value: 5.1, valueLow: 4.95, valueHigh: 5.25, date: '2026-12-05' },
        { week: 4, x: 4.12, z: -2.36, zLow: -2.6, zHigh: -2.12, value: 5.25, valueLow: 5.02, valueHigh: 5.48, date: '2026-12-26' },
      ],
      notes: [],
    },
    height: {
      metric: 'height',
      metricLabel: '身长/身高',
      horizonWeeks: 4,
      method: 'theil_sen_damped',
      currentZ: -0.4,
      currentValue: 60.2,
      slopePerWeek: 0.01,
      r2: 0.5,
      residualSd: 0.1,
      trendLabel: '平稳',
      verdict: '未来 4 周身长/身高预计维持原有通道，趋势平稳',
      points: [
        { week: 4, x: 4.12, z: -0.37, zLow: -0.6, zHigh: -0.14, value: 62.4, valueLow: 61.5, valueHigh: 63.3, date: '2026-12-26' },
      ],
      notes: [],
    },
    head: {
      metric: 'head',
      metricLabel: '头围',
      horizonWeeks: 4,
      method: 'insufficient_data',
      currentZ: -0.3,
      currentValue: 39.8,
      slopePerWeek: 0,
      r2: 0,
      residualSd: 0,
      trendLabel: '数据不足',
      verdict: '记录满 3 次后自动生成未来 4 周生长趋势预测',
      points: [],
      notes: ['至少需要 3 条有效记录'],
    },
  },
  risk: {
    level: 'watch',
    label: '关注',
    color: '#E8B23A',
    score: 4,
    breakdown: { growth: 4, feeding: 0, development: 0 },
    matchedRule: 'W1_单项或双项异常',
    explanation: '体重增速放缓，建议加强营养与随访复测',
    growthAlertLevel: 'orange',
  },
  context: {
    feeding: { source: 'none', evidence: {} },
    development: { source: 'none', evidence: {} },
  },
  actions: [
    { actor: 'nurse', priority: 'medium', text: '随访护士核对奶量' },
    { actor: 'family', priority: 'high', text: '1 周内固定同一秤具复测体重' },
    { actor: 'family', priority: 'medium', text: '记录连续 3 天喂养日记' },
    { actor: 'family', priority: 'low', text: '保持充足喂养频次' },
  ],
  generatedAt: '2026-12-01T10:00:00Z',
  rulesVersion: 'growth-alert/r1',
  ...overrides,
});

const get = mock(async (url: string, params?: Record<string, unknown>) => {
  if (url.endsWith('/growth/assessment')) {
    const withNarrative = Boolean(params?.withNarrative);
    return {
      data: {
        status: 'success',
        data: makeAssessment(
          withNarrative
            ? {
                narrative: {
                  headline: '当前需关注体重追赶',
                  summary: '宝宝当前体重 Z=-2.10（第1.8百分位），近期增速放缓。',
                  familyTips: ['1 周内固定秤具复测', '记录每日奶量'],
                  nurseNote: '评估喂养能量密度',
                  watchPoints: ['未来 4 周体重是否继续下滑'],
                  source: 'template',
                },
              }
            : {},
        ),
      },
    };
  }
  const records: GrowthRecord[] = [
    { id: 1, metric: 'weight', value: 5.05, unit: 'kg', recordedAt: '2026-11-28' },
  ];
  return { data: { status: 'success', data: records } };
});

const post = mock(async () => ({
  data: {
    status: 'success',
    data: { id: 2, babyId: 7, metric: 'weight', value: 5.2, unit: 'kg', recordedAt: '2026-12-01' },
  },
}));

const put = mock(async () => ({
  data: {
    status: 'success',
    data: { id: 1, babyId: 7, metric: 'weight', value: 5.1, unit: 'kg', recordedAt: '2026-11-28' },
  },
}));

const del = mock(async () => ({ data: { status: 'success' } }));

mock.module('../src/services/api/client', () => ({
  api: { get, post, put, delete: del },
}));

const {
  buildGrowthAlertCardModel,
  canShowGrowthNarrative,
} = await import('../src/components/growth/growthAlertViewModel');
const { buildChartOption } = await import('../src/components/growth/chartOptions');
const {
  upsertFeedingLog,
  createDevelopmentAssessment,
} = await import('../src/services/api/growth');
const { useGrowthStore } = await import('../src/store/growthStore');

describe('growthAlertViewModel', () => {
  test('assessment 为 null 时返回 null', () => {
    expect(buildGrowthAlertCardModel(null, 'weight')).toBeNull();
  });

  test('色卡与 growthMetrics 统一且截取最多 3 条默认原因', () => {
    const redModel = buildGrowthAlertCardModel(
      makeAssessment({
        alert: {
          ...makeAssessment().alert,
          level: 'red',
          levelLabel: '红色预警',
          color: '#D94A4A',
        },
      }),
      'weight',
    );
    expect(redModel?.alert.color).toBe('#D94A4A');
    expect(redModel?.alert.reasons).toHaveLength(3);
    expect(redModel?.alert.extraReasonsCount).toBe(1);
    expect(redModel?.actions[0].actor).toBe('family');
  });

  test('随 activeMetric 切换未来 4 周预测卡片与不足 3 条提示', () => {
    const assessment = makeAssessment();

    const weightModel = buildGrowthAlertCardModel(assessment, 'weight')!;
    expect(weightModel.forecast.metricLabel).toBe('体重');
    expect(weightModel.forecast.hasPrediction).toBe(true);
    expect(weightModel.forecast.trendLabel).toBe('下降');
    expect(weightModel.forecast.predictedSummary).toContain('5.25 kg');
    expect(weightModel.forecast.currentSummary).toContain('第1.8百分位');

    const heightModel = buildGrowthAlertCardModel(assessment, 'height')!;
    expect(heightModel.forecast.metricLabel).toBe('身长/身高');
    expect(heightModel.forecast.hasPrediction).toBe(true);
    expect(heightModel.forecast.predictedSummary).toContain('62.4 cm');

    const headModel = buildGrowthAlertCardModel(assessment, 'head')!;
    expect(headModel.forecast.metricLabel).toBe('头围');
    expect(headModel.forecast.hasPrediction).toBe(false);
    expect(headModel.forecast.verdict).toContain('3 次');
  });

  test('标准降级、覆盖提示、空上下文提示及解读映射正确输出', () => {
    const model = buildGrowthAlertCardModel(
      makeAssessment({
        narrative: {
          headline: '当前需关注体重追赶',
          summary: '体重 Z=-2.10',
          familyTips: ['复测体重'],
          nurseNote: '随访',
          watchPoints: ['观察奶量'],
          source: 'llm',
        },
      }),
      'weight',
    )!;

    expect(model.notices.some((n) => n.includes('WHO'))).toBe(true);
    expect(model.notices.some((n) => n.includes('超出标准覆盖范围'))).toBe(true);
    expect(model.contextHint).toContain('喂养与发育');
    expect(model.narrative?.headline).toBe('当前需关注体重追赶');
    expect(model.narrative?.source).toBe('llm');
  });

  test('canShowGrowthNarrative 严格受 featuresLoaded 与 ai_qa 双重控制', () => {
    expect(canShowGrowthNarrative(false, true)).toBe(false);
    expect(canShowGrowthNarrative(true, false)).toBe(false);
    expect(canShowGrowthNarrative(true, true)).toBe(true);
  });
});

describe('useGrowthStore 评估联动与跨账号清理', () => {
  beforeEach(() => {
    get.mockClear();
    post.mockClear();
    put.mockClear();
    del.mockClear();
    useGrowthStore.getState().clear();
  });

  test('fetchAssessment 拉取评估并支持 withNarrative 独立 loading', async () => {
    const base = await useGrowthStore.getState().fetchAssessment(7);
    expect(base?.alert.level).toBe('orange');
    expect(useGrowthStore.getState().assessments[7]?.alert.level).toBe('orange');
    expect(useGrowthStore.getState().assessmentLoading).toBe(false);
    expect(useGrowthStore.getState().assessmentError).toBeNull();
    expect(get).toHaveBeenCalledWith('/babies/7/growth/assessment', {
      withNarrative: 0,
      horizonWeeks: 4,
      useStoredContext: 1,
    });

    const withNar = await useGrowthStore.getState().fetchAssessment(7, { withNarrative: true });
    expect(withNar?.narrative?.headline).toBe('当前需关注体重追赶');
    expect(useGrowthStore.getState().narrativeLoading).toBe(false);
    expect(get).toHaveBeenCalledWith('/babies/7/growth/assessment', {
      withNarrative: 1,
      horizonWeeks: 4,
      useStoredContext: 1,
    });
  });

  test('fetchAssessment 异常时不抛错且写入 assessmentError', async () => {
    get.mockImplementationOnce(async () => {
      throw new Error('网络超时');
    });

    const res = await useGrowthStore.getState().fetchAssessment(7);
    expect(res).toBeNull();
    expect(useGrowthStore.getState().assessmentError).toBe('网络超时');
    expect(useGrowthStore.getState().assessmentLoading).toBe(false);
  });

  test('add / update / remove 成长记录成功后自动刷新评估；clear 清空评估状态', async () => {
    await useGrowthStore.getState().add(7, [{ metric: 'weight', value: 5.2, recordedAt: '2026-12-01' }]);
    await Promise.resolve();
    expect(get.mock.calls.some(([u]) => u === '/babies/7/growth/assessment')).toBe(true);

    get.mockClear();
    useGrowthStore.setState((state) => ({
      records: {
        ...state.records,
        7: [{ id: 1, metric: 'weight', value: 5.05, unit: 'kg', recordedAt: '2026-11-28' }],
      },
    }));
    await useGrowthStore.getState().update(1, { value: 5.1 });
    await Promise.resolve();
    expect(get.mock.calls.some(([u]) => u === '/babies/7/growth/assessment')).toBe(true);

    get.mockClear();
    await useGrowthStore.getState().remove(1, 7);
    await Promise.resolve();
    expect(get.mock.calls.some(([u]) => u === '/babies/7/growth/assessment')).toBe(true);

    useGrowthStore.getState().clear();
    expect(useGrowthStore.getState().assessments).toEqual({});
    expect(useGrowthStore.getState().assessmentError).toBeNull();
  });
});

describe('PR-2：未来 4 周预测曲线叠画、unifiedRisk 分歧提示与喂养发育接口', () => {
  const baseCurveModel = {
    axis: { xMin: 0, xMax: 4, yMin: 2, yMax: 8 },
    standardPoints: [
      { x: 0, p3: 2.5, p15: 2.9, p50: 3.3, p85: 3.9, p97: 4.4 },
      { x: 4, p3: 5.5, p15: 6.1, p50: 6.8, p85: 7.5, p97: 8.2 },
    ],
    userPoints: [
      { x: 1, value: 4.1, recordedAt: '2026-09-01', note: '', percentile: 50 },
      { x: 3.2, value: 5.05, recordedAt: '2026-11-28', note: '', percentile: 2 },
    ],
    meta: {
      standard: 'WHO' as const,
      axisUnit: 'month' as const,
      isPremature: true,
      ageType: 'corrected' as const,
      diagnostic: { total: 2, usable: 2, skipped: 0 },
    },
    assessment: { zone: '偏低', trend: '下降', text: '' },
  };

  test('buildChartOption 叠画未来 4 周预测虚线及上下置信界并自动扩展坐标轴', () => {
    const forecastPoints = makeAssessment().forecast.weight!.points;
    const opt: any = buildChartOption(
      baseCurveModel as any,
      { p97: true, p85: true, p50: true, p15: true, p3: true, user: true, forecast: true },
      'weight',
      forecastPoints,
      'month',
    );
    const forecastSeries = opt.series.find((s: any) => s.name === '预测');
    expect(forecastSeries).toBeDefined();
    expect(forecastSeries.lineStyle.type).toBe('dashed');
    // 起点与最后一实测点相接，再接 2 个预测点
    expect(forecastSeries.data).toEqual([
      [3.2, 5.05],
      [3.43, 5.1],
      [4.12, 5.25],
    ]);
    expect(opt.series.some((s: any) => s.name === '预测上限')).toBe(true);
    expect(opt.series.some((s: any) => s.name === '预测下限')).toBe(true);
    expect(opt.xAxis.max).toBeGreaterThanOrEqual(4.12);
  });

  test('当预测横轴单位与当前图表横轴单位不一致时不叠加预测线', () => {
    const forecastPoints = makeAssessment().forecast.weight!.points;
    const opt: any = buildChartOption(
      baseCurveModel as any,
      { p97: true, p85: true, p50: true, p15: true, p3: true, user: true, forecast: true },
      'weight',
      forecastPoints,
      'week',
    );
    expect(opt.series.some((s: any) => s.name === '预测')).toBe(false);
  });

  test('unifiedRisk 存在分歧时透出 unifiedNotice 说明', () => {
    const model = buildGrowthAlertCardModel(
      makeAssessment({
        unifiedRisk: {
          level: 'red',
          levelLabel: '红色预警',
          color: '#D94A4A',
          sources: { growth: 'orange', carePlan: 'red' },
          diverged: true,
          reason: '个性化照护判为红色预警，而生长监测判为橙色预警',
        },
      }),
      'weight',
    ) as any;
    expect(model.unifiedNotice).toContain('个性化照护判为红色预警');
  });

  test('upsertFeedingLog 与 createDevelopmentAssessment 映射正确接口路径', async () => {
    post.mockClear();
    await upsertFeedingLog(7, { recordDate: '2026-12-16', feedType: 'mixed', totalVolumeMl: 620, refusal: true });
    expect(post).toHaveBeenCalledWith('/babies/7/feeding', {
      recordDate: '2026-12-16',
      feedType: 'mixed',
      totalVolumeMl: 620,
      refusal: true,
    });

    post.mockClear();
    await createDevelopmentAssessment(7, { motorDelay: true, assessedBy: '家长自评' });
    expect(post).toHaveBeenCalledWith('/babies/7/development', {
      motorDelay: true,
      assessedBy: '家长自评',
    });
  });
});
