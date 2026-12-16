import React, { useMemo, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { IconSymbol } from '@/components/ui/icon-symbol';
import { organicTheme } from '@/constants/theme';
import { LEVEL_COLOR, LEVEL_LABEL } from '@/domain/growthCurve/growthMetrics';
import type {
  GrowthAlertLevel,
  GrowthAssessment,
  GrowthMetric,
  GrowthRiskLevel,
} from '@/types/growth';

const ALERT_BG: Record<GrowthAlertLevel, string> = {
  green: '#EFFAF3',
  yellow: '#FFF9EB',
  orange: '#FFF4EC',
  red: '#FFF1F0',
};

const RISK_META: Record<GrowthRiskLevel, { label: string; color: string; bg: string }> = {
  normal: { label: '正常', color: '#2E9E5B', bg: '#EFFAF3' },
  watch: { label: '关注', color: '#E8B23A', bg: '#FFF9EB' },
  high: { label: '高风险', color: '#D94A4A', bg: '#FFF1F0' },
};

const METRIC_LABELS: Record<GrowthMetric, string> = {
  weight: '体重',
  height: '身长/身高',
  head: '头围',
};

export interface GrowthAlertPanelProps {
  assessment: GrowthAssessment | null;
  activeMetric: GrowthMetric;
  recordCount: number;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export const GrowthAlertPanel: React.FC<GrowthAlertPanelProps> = ({
  assessment,
  activeMetric,
  recordCount,
  loading,
  error,
  onRetry,
}) => {
  const [expanded, setExpanded] = useState(false);

  const forecastView = useMemo(() => {
    if (!assessment) return null;
    const block = assessment.metrics?.[activeMetric];
    const fc = assessment.forecast?.[activeMetric];
    const unit = block?.unit || (activeMetric === 'weight' ? 'kg' : 'cm');
    const latest = block?.latest;
    const latestText = latest
      ? `${latest.value} ${unit}${latest.z != null ? ` (Z=${latest.z >= 0 ? '+' : ''}${latest.z.toFixed(2)})` : ''}`
      : '暂无有效记录';
    const points = fc?.points || [];
    const lastPt = points.length > 0 ? points[points.length - 1] : null;
    const predictedText = lastPt
      ? `第 ${lastPt.week} 周预计 ${lastPt.value} ${unit} (${lastPt.valueLow}~${lastPt.valueHigh})`
      : '';
    return {
      metricLabel: block?.label || fc?.metricLabel || METRIC_LABELS[activeMetric],
      horizonWeeks: fc?.horizonWeeks ?? 4,
      trendLabel: fc?.trendLabel || block?.trend || '数据不足',
      verdict: fc?.verdict || '记录满 3 次后自动生成未来 4 周生长趋势预测',
      latestText,
      predictedText,
    };
  }, [assessment, activeMetric]);

  if (recordCount === 0 && !assessment && !loading) {
    return (
      <View style={styles.card}>
        <Text style={styles.mutedText}>
          添加身高、体重或头围记录后，自动开启分级预警与未来 4 周趋势预测
        </Text>
      </View>
    );
  }

  if (loading && !assessment) {
    return (
      <View style={styles.card}>
        <Text style={styles.mutedText}>正在生成生长预警与趋势预测...</Text>
      </View>
    );
  }

  if (error && !assessment) {
    return (
      <View style={[styles.card, styles.rowBetween]}>
        <Text style={[styles.mutedText, { flex: 1 }]}>预警评估暂未就绪：{error}</Text>
        <TouchableOpacity style={styles.retryBtn} onPress={onRetry}>
          <Text style={styles.retryText}>重试</Text>
        </TouchableOpacity>
      </View>
    );
  }

  if (!assessment || !forecastView) {
    return null;
  }

  const alertLevel: GrowthAlertLevel =
    assessment.alert?.level && assessment.alert.level in LEVEL_COLOR
      ? assessment.alert.level
      : 'green';
  const alertColor = LEVEL_COLOR[alertLevel];
  const alertLabel = assessment.alert?.levelLabel || LEVEL_LABEL[alertLevel];
  const riskMeta = RISK_META[assessment.risk?.level || 'normal'] || RISK_META.normal;
  const reasons = assessment.alert?.reasons || [];
  const actions = assessment.actions || [];
  const unifiedNotice =
    assessment.unifiedRisk?.diverged && assessment.unifiedRisk.reason
      ? assessment.unifiedRisk.reason
      : null;

  return (
    <View style={styles.wrap}>
      <View style={styles.card}>
        <View style={styles.headerRow}>
          <View style={styles.titleRow}>
            <IconSymbol size={16} name="bell.fill" color={alertColor} />
            <Text style={styles.cardTitle}>生长监测与预警</Text>
            <View style={[styles.badge, { backgroundColor: ALERT_BG[alertLevel] }]}>
              <Text style={[styles.badgeText, { color: alertColor }]}>{alertLabel}</Text>
            </View>
          </View>
          <View style={[styles.badge, { backgroundColor: riskMeta.bg }]}>
            <Text style={[styles.badgeText, { color: riskMeta.color }]}>
              风险：{assessment.risk?.label || riskMeta.label}
            </Text>
          </View>
        </View>

        <Text style={styles.summaryText}>
          {assessment.risk?.explanation ||
            reasons[0]?.detail ||
            '当前生长曲线轨迹稳定，请继续保持常规随访记录。'}
        </Text>

        {unifiedNotice && (
          <View style={styles.noticeBox}>
            <Text style={styles.noticeText}>综合提醒：{unifiedNotice}</Text>
          </View>
        )}

        {(reasons.length > 0 || actions.length > 0) && (
          <>
            {expanded && (
              <View style={styles.detailsBox}>
                {reasons.map((r) => (
                  <Text key={`${r.code}-${r.metric}`} style={styles.detailLine}>
                    • [{r.metricLabel || '指标'}] {r.title}：{r.detail}
                  </Text>
                ))}
                {actions.slice(0, 3).map((a, idx) => (
                  <Text key={idx} style={styles.detailLine}>
                    • 建议：{a.text}
                  </Text>
                ))}
              </View>
            )}
            <TouchableOpacity style={styles.toggleBtn} onPress={() => setExpanded((v) => !v)}>
              <Text style={styles.toggleText}>{expanded ? '收起详情' : '查看触发依据与建议'}</Text>
            </TouchableOpacity>
          </>
        )}
      </View>

      <View style={styles.card}>
        <View style={styles.headerRow}>
          <View style={styles.titleRow}>
            <IconSymbol
              size={16}
              name="chart.line.uptrend.xyaxis"
              color={organicTheme.colors.primary.main}
            />
            <Text style={styles.cardTitle}>
              {forecastView.metricLabel} · 未来 {forecastView.horizonWeeks} 周趋势
            </Text>
          </View>
          <View style={[styles.badge, { backgroundColor: organicTheme.colors.primary.pale }]}>
            <Text style={[styles.badgeText, { color: '#B85848' }]}>
              {forecastView.trendLabel}
            </Text>
          </View>
        </View>

        <Text style={styles.summaryText}>{forecastView.verdict}</Text>

        <View style={styles.forecastGrid}>
          <View style={styles.forecastCol}>
            <Text style={styles.forecastColLabel}>当前实测</Text>
            <Text style={styles.forecastColValue}>{forecastView.latestText}</Text>
          </View>
          {Boolean(forecastView.predictedText) && (
            <View style={[styles.forecastCol, styles.forecastColAccent]}>
              <Text style={styles.forecastColLabel}>预测区间</Text>
              <Text style={[styles.forecastColValue, styles.forecastColHighlight]}>
                {forecastView.predictedText}
              </Text>
            </View>
          )}
        </View>
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  wrap: {
    gap: organicTheme.spacing.sm,
    marginBottom: organicTheme.spacing.md,
  },
  card: {
    backgroundColor: organicTheme.colors.background.paper,
    padding: organicTheme.spacing.lg,
    borderRadius: organicTheme.shapes.borderRadius.soft,
    marginBottom: organicTheme.spacing.sm,
  },
  rowBetween: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: organicTheme.spacing.sm,
  },
  headerRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: organicTheme.spacing.xs,
    marginBottom: organicTheme.spacing.xs,
  },
  titleRow: {
    flex: 1,
    flexDirection: 'row',
    alignItems: 'center',
    flexWrap: 'wrap',
    gap: 6,
  },
  cardTitle: {
    fontSize: organicTheme.typography.fontSize.lg,
    fontWeight: organicTheme.typography.fontWeight.semibold,
    color: organicTheme.colors.text.primary,
  },
  badge: {
    paddingHorizontal: 10,
    paddingVertical: 3,
    borderRadius: organicTheme.shapes.borderRadius.pill,
  },
  badgeText: {
    fontSize: organicTheme.typography.fontSize.base,
    fontWeight: organicTheme.typography.fontWeight.semibold,
  },
  summaryText: {
    fontSize: organicTheme.typography.fontSize.md,
    color: organicTheme.colors.text.primary,
    lineHeight: 24,
  },
  mutedText: {
    fontSize: organicTheme.typography.fontSize.md,
    color: organicTheme.colors.text.secondary,
    lineHeight: 24,
  },
  retryBtn: {
    paddingHorizontal: 14,
    paddingVertical: 5,
    borderRadius: organicTheme.shapes.borderRadius.pill,
    backgroundColor: organicTheme.colors.primary.pale,
  },
  retryText: {
    fontSize: organicTheme.typography.fontSize.base,
    color: '#B85848',
    fontWeight: organicTheme.typography.fontWeight.semibold,
  },
  noticeBox: {
    marginTop: organicTheme.spacing.xs,
    padding: organicTheme.spacing.sm,
    borderRadius: organicTheme.shapes.borderRadius.cozy,
    backgroundColor: '#FFF6EE',
  },
  noticeText: {
    fontSize: organicTheme.typography.fontSize.base,
    color: '#9A4A1C',
    lineHeight: 22,
  },
  detailsBox: {
    marginTop: organicTheme.spacing.sm,
    paddingTop: organicTheme.spacing.sm,
    borderTopWidth: 1,
    borderTopColor: organicTheme.colors.border.light,
    gap: 4,
  },
  detailLine: {
    fontSize: organicTheme.typography.fontSize.base,
    color: organicTheme.colors.text.secondary,
    lineHeight: 22,
  },
  toggleBtn: {
    marginTop: organicTheme.spacing.xs,
    alignSelf: 'flex-start',
  },
  toggleText: {
    fontSize: organicTheme.typography.fontSize.base,
    color: '#B85848',
    fontWeight: organicTheme.typography.fontWeight.semibold,
  },
  forecastGrid: {
    flexDirection: 'row',
    gap: organicTheme.spacing.sm,
    marginTop: organicTheme.spacing.sm,
  },
  forecastCol: {
    flex: 1,
    padding: organicTheme.spacing.sm,
    borderRadius: organicTheme.shapes.borderRadius.cozy,
    backgroundColor: organicTheme.colors.background.cream,
    gap: 2,
  },
  forecastColAccent: {
    backgroundColor: '#F6F3FF',
  },
  forecastColLabel: {
    fontSize: organicTheme.typography.fontSize.base,
    color: organicTheme.colors.text.tertiary,
  },
  forecastColValue: {
    fontSize: organicTheme.typography.fontSize.base,
    color: organicTheme.colors.text.primary,
    lineHeight: 22,
  },
  forecastColHighlight: {
    color: '#6B4BC7',
    fontWeight: organicTheme.typography.fontWeight.semibold,
  },
});
