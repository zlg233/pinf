import { LEVEL_COLOR, LEVEL_LABEL } from '@/domain/growthCurve/growthMetrics';
import type {
  GrowthAction,
  GrowthAlertLevel,
  GrowthAlertReason,
  GrowthAssessment,
  GrowthForecastPoint,
  GrowthMetric,
  GrowthNarrative,
  GrowthRiskLevel,
} from '@/types/growth';

interface SurfacePalette {
  bg: string;
  border: string;
}

const ALERT_SURFACE: Record<GrowthAlertLevel, SurfacePalette> = {
  green: { bg: '#EFFAF3', border: 'rgba(46, 158, 91, 0.25)' },
  yellow: { bg: '#FFF9EB', border: 'rgba(232, 178, 58, 0.32)' },
  orange: { bg: '#FFF4EC', border: 'rgba(232, 130, 58, 0.28)' },
  red: { bg: '#FFF1F0', border: 'rgba(217, 74, 74, 0.28)' },
};

const RISK_META: Record<GrowthRiskLevel, { label: string; color: string } & SurfacePalette> = {
  normal: {
    label: '正常',
    color: '#2E9E5B',
    bg: '#EFFAF3',
    border: 'rgba(46, 158, 91, 0.25)',
  },
  watch: {
    label: '关注',
    color: '#E8B23A',
    bg: '#FFF9EB',
    border: 'rgba(232, 178, 58, 0.32)',
  },
  high: {
    label: '高风险',
    color: '#D94A4A',
    bg: '#FFF1F0',
    border: 'rgba(217, 74, 74, 0.28)',
  },
};

const METRIC_LABELS: Record<GrowthMetric, string> = {
  weight: '体重',
  height: '身长/身高',
  head: '头围',
};

export interface GrowthAlertCardModel {
  alert: {
    level: GrowthAlertLevel;
    label: string;
    color: string;
    bg: string;
    border: string;
    confidenceNote: string | null;
    reasons: GrowthAlertReason[];
    allReasons: GrowthAlertReason[];
    extraReasonsCount: number;
  };
  risk: {
    level: GrowthRiskLevel;
    label: string;
    color: string;
    bg: string;
    border: string;
    explanation: string;
  };
  actions: GrowthAction[];
  allActions: GrowthAction[];
  forecast: {
    metricLabel: string;
    horizonWeeks: number;
    hasPrediction: boolean;
    trendLabel: string;
    trendTone: 'up' | 'down' | 'stable' | 'muted';
    verdict: string;
    currentSummary: string;
    predictedSummary: string;
    points: GrowthForecastPoint[];
    notes: string[];
  };
  notices: string[];
  unifiedNotice: string | null;
  contextHint: string | null;
  narrative: GrowthNarrative | null;
}

export function canShowGrowthNarrative(featuresLoaded: boolean, aiQaEnabled: boolean): boolean {
  return Boolean(featuresLoaded && aiQaEnabled);
}

function resolveTrendTone(trendLabel: string): 'up' | 'down' | 'stable' | 'muted' {
  if (trendLabel.includes('下降') || trendLabel.includes('下滑')) return 'down';
  if (trendLabel.includes('上升') || trendLabel.includes('追赶')) return 'up';
  if (trendLabel.includes('平稳')) return 'stable';
  return 'muted';
}

function getContextSource(assessment: GrowthAssessment, key: 'feeding' | 'development'): string {
  const block = assessment.context?.[key] as { source?: string } | undefined;
  return block?.source ?? 'none';
}

export function buildGrowthAlertCardModel(
  assessment: GrowthAssessment | null,
  activeMetric: GrowthMetric,
): GrowthAlertCardModel | null {
  if (!assessment) return null;

  const rawAlertLevel = assessment.alert?.level;
  const alertLevel: GrowthAlertLevel =
    rawAlertLevel && rawAlertLevel in LEVEL_COLOR ? rawAlertLevel : 'green';
  const alertSurface = ALERT_SURFACE[alertLevel];
  const allReasons = assessment.alert?.reasons || [];
  const visibleReasons = allReasons.slice(0, 3);

  const rawRiskLevel = assessment.risk?.level;
  const riskLevel: GrowthRiskLevel =
    rawRiskLevel && rawRiskLevel in RISK_META ? rawRiskLevel : 'normal';
  const riskMeta = RISK_META[riskLevel];

  const sortedActions = [...(assessment.actions || [])].sort((a, b) => {
    const aFamily = a.actor === 'family' ? 0 : 1;
    const bFamily = b.actor === 'family' ? 0 : 1;
    return aFamily - bFamily;
  });

  const metricBlock = assessment.metrics?.[activeMetric];
  const fc = assessment.forecast?.[activeMetric];
  const metricLabel = metricBlock?.label || fc?.metricLabel || METRIC_LABELS[activeMetric];
  const unit = metricBlock?.unit || (activeMetric === 'weight' ? 'kg' : 'cm');
  const horizonWeeks = fc?.horizonWeeks ?? 4;
  const points = fc?.points || [];
  const hasPrediction = points.length > 0;
  const trendLabel = fc?.trendLabel || metricBlock?.trend || '数据不足';

  let currentSummary = '暂无有效测量记录';
  const latest = metricBlock?.latest;
  if (latest) {
    const parts: string[] = [];
    if (latest.z !== null && latest.z !== undefined) {
      parts.push(`Z=${latest.z >= 0 ? '+' : ''}${latest.z.toFixed(2)}`);
    }
    if (latest.percentile !== null && latest.percentile !== undefined) {
      parts.push(`第${latest.percentile.toFixed(1)}百分位`);
    }
    currentSummary =
      parts.length > 0
        ? `${latest.value} ${unit}（${parts.join(' · ')}）`
        : `${latest.value} ${unit}`;
  }

  let predictedSummary = '';
  if (hasPrediction) {
    const lastPt = points[points.length - 1];
    predictedSummary = `第 ${lastPt.week} 周预计 ${lastPt.value} ${unit}（区间 ${lastPt.valueLow}~${lastPt.valueHigh} ${unit}）`;
  }

  const notices: string[] = [];
  if (assessment.standard?.fallback?.reason) {
    notices.push(assessment.standard.fallback.reason);
  }
  for (const w of assessment.coverage?.warnings || []) {
    if (w && !notices.includes(w)) {
      notices.push(w);
    }
  }

  const feedingSource = getContextSource(assessment, 'feeding');
  const devSource = getContextSource(assessment, 'development');
  const contextHint =
    feedingSource === 'none' && devSource === 'none'
      ? '当前仅基于生长记录评估，补充喂养与发育数据可进一步提升综合风险识别'
      : null;

  const confidenceNote =
    assessment.alert?.confidence === 'none'
      ? '有效记录较少，建议持续记录后复核'
      : assessment.alert?.confidence === 'medium'
        ? '记录数有限，部分速度规则暂未启用'
        : null;

  const unifiedNotice =
    assessment.unifiedRisk?.diverged && assessment.unifiedRisk.reason
      ? assessment.unifiedRisk.reason
      : null;

  return {
    alert: {
      level: alertLevel,
      label: assessment.alert?.levelLabel || LEVEL_LABEL[alertLevel],
      color: LEVEL_COLOR[alertLevel],
      bg: alertSurface.bg,
      border: alertSurface.border,
      confidenceNote,
      reasons: visibleReasons,
      allReasons,
      extraReasonsCount: Math.max(0, allReasons.length - visibleReasons.length),
    },
    risk: {
      level: riskLevel,
      label: assessment.risk?.label || riskMeta.label,
      color: assessment.risk?.color || riskMeta.color,
      bg: riskMeta.bg,
      border: riskMeta.border,
      explanation: assessment.risk?.explanation || '',
    },
    actions: sortedActions.slice(0, 3),
    allActions: sortedActions,
    forecast: {
      metricLabel,
      horizonWeeks,
      hasPrediction,
      trendLabel,
      trendTone: resolveTrendTone(trendLabel),
      verdict: fc?.verdict || '记录满 3 次后自动生成未来 4 周生长趋势预测',
      currentSummary,
      predictedSummary,
      points,
      notes: fc?.notes || [],
    },
    notices,
    unifiedNotice,
    contextHint,
    narrative: assessment.narrative ?? null,
  };
}
