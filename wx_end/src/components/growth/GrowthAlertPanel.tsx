import React, { useMemo, useState } from 'react';
import { View, Text } from '@tarojs/components';
import { OrganicCard } from '@/components/ui/OrganicCard';
import { OrganicIcon } from '@/components/ui/OrganicIcon';
import type { GrowthAssessment, GrowthMetric } from '@/types/growth';
import { buildGrowthAlertCardModel } from './growthAlertViewModel';
import './GrowthAlertPanel.scss';

export interface GrowthAlertPanelProps {
  assessment: GrowthAssessment | null;
  activeMetric: GrowthMetric;
  recordCount: number;
  loading: boolean;
  error: string | null;
  narrativeLoading: boolean;
  showNarrativeAction: boolean;
  onRetry: () => void;
  onRequestNarrative: () => void;
  onOpenFeeding?: () => void;
  onOpenDevelopment?: () => void;
  onSubscribeAlert?: () => void;
}

export const GrowthAlertPanel: React.FC<GrowthAlertPanelProps> = ({
  assessment,
  activeMetric,
  recordCount,
  loading,
  error,
  narrativeLoading,
  showNarrativeAction,
  onRetry,
  onRequestNarrative,
  onOpenFeeding,
  onOpenDevelopment,
  onSubscribeAlert,
}) => {
  const [expanded, setExpanded] = useState(false);

  const model = useMemo(
    () => buildGrowthAlertCardModel(assessment, activeMetric),
    [assessment, activeMetric],
  );

  if (recordCount === 0 && !model && !loading) {
    return (
      <OrganicCard variant="soft" style={{ margin: '12px 16px 0' }}>
        <View className="growth-alert-panel__empty">
          <OrganicIcon name="shield" size={16} color="#C96453" />
          <Text className="growth-alert-panel__empty-text">
            添加身高、体重或头围记录后，自动开启分级预警与未来 4 周趋势预测
          </Text>
        </View>
      </OrganicCard>
    );
  }

  if (loading && !model) {
    return (
      <OrganicCard variant="default" style={{ margin: '12px 16px 0' }}>
        <View className="growth-alert-panel__empty">
          <OrganicIcon name="sparkles" size={16} color="#C96453" />
          <Text className="growth-alert-panel__empty-text">正在生成生长预警与趋势预测...</Text>
        </View>
      </OrganicCard>
    );
  }

  if (error && !model) {
    return (
      <OrganicCard variant="default" style={{ margin: '12px 16px 0' }}>
        <View className="growth-alert-panel__error-row">
          <Text className="growth-alert-panel__error-text">
            预警评估暂未就绪：{error}
          </Text>
          <View
            className="growth-alert-panel__retry-btn"
            onClick={onRetry}
            hoverClass="growth-alert-panel__btn--pressed"
          >
            <Text className="growth-alert-panel__retry-text">重试</Text>
          </View>
        </View>
      </OrganicCard>
    );
  }

  if (!model) {
    return null;
  }

  const hasDetails =
    model.alert.allReasons.length > 0 ||
    model.allActions.length > 0 ||
    model.notices.length > 0 ||
    Boolean(model.contextHint);

  return (
    <View className="growth-alert-panel">
      {/* ════ 1. 三级预警与综合风险卡 ════ */}
      <OrganicCard variant="default" style={{ margin: '12px 16px 0' }}>
        <View className="growth-alert-panel__header">
          <View className="growth-alert-panel__title-row">
            <OrganicIcon name="shield" size={17} color={model.alert.color} />
            <Text className="growth-alert-panel__title">生长监测与预警</Text>
            <View
              className="growth-alert-panel__pill"
              style={{
                backgroundColor: model.alert.bg,
                borderColor: model.alert.border,
              }}
            >
              <Text
                className="growth-alert-panel__pill-text"
                style={{ color: model.alert.color }}
              >
                {model.alert.label}
              </Text>
            </View>
          </View>

          <View
            className="growth-alert-panel__pill"
            style={{
              backgroundColor: model.risk.bg,
              borderColor: model.risk.border,
            }}
          >
            <Text
              className="growth-alert-panel__pill-text"
              style={{ color: model.risk.color }}
            >
              风险：{model.risk.label}
            </Text>
          </View>
        </View>

        <Text className="growth-alert-panel__summary">
          {model.risk.explanation ||
            model.alert.reasons[0]?.detail ||
            '当前生长曲线轨迹稳定，请继续保持常规随访记录。'}
        </Text>

        {model.unifiedNotice && (
          <View className="growth-alert-panel__unified-notice">
            <Text className="growth-alert-panel__unified-notice-text">
              综合提醒：{model.unifiedNotice}
            </Text>
          </View>
        )}

        {model.alert.reasons.length > 0 && (
          <View className="growth-alert-panel__reason-chips">
            {model.alert.reasons.map((r) => (
              <View key={r.code + r.metric} className="growth-alert-panel__reason-chip">
                <Text className="growth-alert-panel__reason-chip-text">{r.title}</Text>
              </View>
            ))}
            {model.alert.extraReasonsCount > 0 && !expanded && (
              <View className="growth-alert-panel__reason-chip">
                <Text className="growth-alert-panel__reason-chip-text">
                  +{model.alert.extraReasonsCount} 项
                </Text>
              </View>
            )}
          </View>
        )}

        {expanded && (
          <View className="growth-alert-panel__details">
            {model.alert.allReasons.length > 0 && (
              <View className="growth-alert-panel__detail-block">
                <Text className="growth-alert-panel__detail-heading">触发依据</Text>
                {model.alert.allReasons.map((reason) => (
                  <Text
                    key={`${reason.code}-${reason.metric}`}
                    className="growth-alert-panel__detail-item"
                  >
                    {'• '}
                    {reason.metricLabel ? `[${reason.metricLabel}] ` : ''}
                    {reason.title}：{reason.detail}
                  </Text>
                ))}
              </View>
            )}

            {model.allActions.length > 0 && (
              <View className="growth-alert-panel__detail-block">
                <Text className="growth-alert-panel__detail-heading">建议行动</Text>
                {model.allActions.map((act, idx) => (
                  <Text key={idx} className="growth-alert-panel__detail-item">
                    {'• '}
                    {act.text}
                  </Text>
                ))}
              </View>
            )}

            {model.alert.confidenceNote && (
              <Text className="growth-alert-panel__meta-note">
                {model.alert.confidenceNote}
              </Text>
            )}

            {model.notices.map((notice, idx) => (
              <Text key={idx} className="growth-alert-panel__meta-note">
                提示：{notice}
              </Text>
            ))}

            {model.contextHint && (
              <Text className="growth-alert-panel__meta-note">
                {model.contextHint}
              </Text>
            )}
          </View>
        )}

        <View className="growth-alert-panel__footer">
          {hasDetails ? (
            <View
              className="growth-alert-panel__link-btn"
              onClick={() => setExpanded((v) => !v)}
              hoverClass="growth-alert-panel__btn--pressed"
            >
              <Text className="growth-alert-panel__link-text">
                {expanded ? '收起详情' : '查看详情与建议'}
              </Text>
            </View>
          ) : (
            <View />
          )}

          {showNarrativeAction && (
            <View
              className="growth-alert-panel__narrative-btn"
              onClick={() => {
                if (!narrativeLoading) onRequestNarrative();
              }}
              hoverClass="growth-alert-panel__btn--pressed"
            >
              <OrganicIcon name="sparkles" size={13} color="#C96453" />
              <Text className="growth-alert-panel__narrative-btn-text">
                {narrativeLoading
                  ? '解读生成中...'
                  : model.narrative
                    ? '刷新解读'
                    : '生成智能解读'}
              </Text>
            </View>
          )}
        </View>

        {(onOpenFeeding || onOpenDevelopment || onSubscribeAlert) && (
          <View className="growth-alert-panel__context-actions">
            {onOpenFeeding && (
              <View
                className="growth-alert-panel__context-btn"
                onClick={onOpenFeeding}
                hoverClass="growth-alert-panel__btn--pressed"
              >
                <Text className="growth-alert-panel__context-btn-text">+ 记今日喂养</Text>
              </View>
            )}
            {onOpenDevelopment && (
              <View
                className="growth-alert-panel__context-btn"
                onClick={onOpenDevelopment}
                hoverClass="growth-alert-panel__btn--pressed"
              >
                <Text className="growth-alert-panel__context-btn-text">+ 记发育评估</Text>
              </View>
            )}
            {onSubscribeAlert && (
              <View
                className="growth-alert-panel__context-btn growth-alert-panel__context-btn--subscribe"
                onClick={onSubscribeAlert}
                hoverClass="growth-alert-panel__btn--pressed"
              >
                <Text className="growth-alert-panel__context-btn-text">订阅预警提醒</Text>
              </View>
            )}
          </View>
        )}

        {model.narrative && (
          <View className="growth-alert-panel__narrative-box">
            <Text className="growth-alert-panel__narrative-headline">
              {model.narrative.headline}
            </Text>
            <Text className="growth-alert-panel__narrative-summary">
              {model.narrative.summary}
            </Text>
            {model.narrative.familyTips.length > 0 && (
              <View className="growth-alert-panel__narrative-tips">
                {model.narrative.familyTips.slice(0, 3).map((tip, idx) => (
                  <Text key={idx} className="growth-alert-panel__narrative-tip">
                    {'• '}
                    {tip}
                  </Text>
                ))}
              </View>
            )}
          </View>
        )}
      </OrganicCard>

      {/* ════ 2. 未来 4 周生长趋势预测卡 ════ */}
      <OrganicCard variant="default" style={{ margin: '10px 16px 0' }}>
        <View className="growth-alert-panel__header">
          <View className="growth-alert-panel__title-row">
            <OrganicIcon name="trend" size={16} color="#C96453" />
            <Text className="growth-alert-panel__title">
              {model.forecast.metricLabel} · 未来 {model.forecast.horizonWeeks} 周趋势
            </Text>
          </View>
          <View
            className={`growth-alert-panel__trend-pill growth-alert-panel__trend-pill--${model.forecast.trendTone}`}
          >
            <Text
              className={`growth-alert-panel__trend-text growth-alert-panel__trend-text--${model.forecast.trendTone}`}
            >
              {model.forecast.trendLabel}
            </Text>
          </View>
        </View>

        <Text className="growth-alert-panel__forecast-verdict">
          {model.forecast.verdict}
        </Text>

        {model.forecast.hasPrediction ? (
          <View className="growth-alert-panel__forecast-grid">
            <View className="growth-alert-panel__forecast-col">
              <Text className="growth-alert-panel__forecast-col-label">当前实测</Text>
              <Text className="growth-alert-panel__forecast-col-value">
                {model.forecast.currentSummary}
              </Text>
            </View>
            <View className="growth-alert-panel__forecast-col growth-alert-panel__forecast-col--accent">
              <Text className="growth-alert-panel__forecast-col-label">
                第 {model.forecast.horizonWeeks} 周预计
              </Text>
              <Text className="growth-alert-panel__forecast-col-value growth-alert-panel__forecast-col-value--highlight">
                {model.forecast.predictedSummary}
              </Text>
            </View>
          </View>
        ) : (
          <View className="growth-alert-panel__forecast-meta">
            <Text className="growth-alert-panel__forecast-line">
              当前：{model.forecast.currentSummary}
            </Text>
          </View>
        )}
      </OrganicCard>
    </View>
  );
};
