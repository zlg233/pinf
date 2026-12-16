/**
 * 成长曲线页面 (Taro/WeChat Mini-Program)
 *
 * 组装成长曲线图表和记录列表的完整成长跟踪页面。
 * 从 React Native 迁移: expo-router useRouter → Taro.useRouter,
 * RN RefreshControl → ScrollView refresherEnabled,
 * RN IconSymbol → Unicode 文本符号
 */

import React, { useEffect, useState } from 'react';
import { View, Text } from '@tarojs/components';
import Taro, { usePullDownRefresh } from '@tarojs/taro';

import { GrowthChartView } from '@/components/growth/GrowthChartView';
import { GrowthAlertPanel } from '@/components/growth/GrowthAlertPanel';
import { canShowGrowthNarrative } from '@/components/growth/growthAlertViewModel';
import { DevelopmentModal, FeedingLogModal } from '@/components/growth/GrowthContextModals';
import { GrowthRecordList } from '@/components/growth/GrowthRecordList';
import GrowthRecordModal from '@/components/home/GrowthRecordModal';
import { OrganicBackground } from '@/components/ui/OrganicBackground';
import { OrganicCard } from '@/components/ui/OrganicCard';
import { OrganicIcon } from '@/components/ui/OrganicIcon';

import { useBabyStore } from '@/store/babyStore';
import { useFeaturesStore } from '@/store/features';
import { useGrowthStore } from '@/store/growthStore';
import { useAuthStore } from '@/store';
import { requestSubscribeMessage } from '@/services/api/notifications';

import type { GrowthMetric } from '@/types/growth';
import type { CreateGrowthInput } from '@/types/growth';

import './index.scss';

type ViewMode = 'chart' | 'list';

export default function GrowthPage() {
  // ── 路由参数 ──
  const router = Taro.useRouter();
  const babyIdFromRoute = router.params?.babyId
    ? Number(router.params.babyId)
    : undefined;

  // ── Store ──
  const { currentBaby, initialize, selectBaby } = useBabyStore();
  const { features, loaded: featuresLoaded, fetchFeatures } = useFeaturesStore();
  const {
    records,
    assessments,
    fetch: fetchGrowth,
    fetchAssessment,
    add: addGrowth,
    update: updateGrowth,
    remove: removeGrowth,
    loading,
    assessmentLoading,
    assessmentError,
    narrativeLoading,
  } = useGrowthStore();

  const { isAuthenticated } = useAuthStore();

  // ── 内部状态 ──
  const [showModal, setShowModal] = useState(false);
  const [showFeedingModal, setShowFeedingModal] = useState(false);
  const [showDevModal, setShowDevModal] = useState(false);
  const [viewMode, setViewMode] = useState<ViewMode>('chart');
  const [metric, setMetric] = useState<GrowthMetric>('weight');
  const [ageType, setAgeType] = useState<'actual' | 'corrected'>('actual');

  // ── 初始化：确保有 baby 数据并加载功能开关 ──
  useEffect(() => {
    if (!featuresLoaded) {
      fetchFeatures().catch(() => {});
    }
    if (!isAuthenticated) return;
    if (!currentBaby && babyIdFromRoute) {
      initialize().then(() => {
        selectBaby(babyIdFromRoute);
      });
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // ── 当 currentBaby 变化时获取成长数据与预警评估 ──
  useEffect(() => {
    if (currentBaby?.id) {
      fetchGrowth(currentBaby.id).catch(() => {});
      fetchAssessment(currentBaby.id).catch(() => {});
    }
  }, [currentBaby?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── 当前宝宝的成长记录与评估 ──
  const currentRecords = currentBaby?.id
    ? records[currentBaby.id] || []
    : [];
  const currentAssessment = currentBaby?.id
    ? assessments[currentBaby.id] ?? null
    : null;

  // ── 是否早产（用于显示矫正月龄切换） ──
  const isPremature = currentBaby
    ? (currentBaby.gestationalWeeks != null && currentBaby.gestationalWeeks < 37) ||
      !!currentBaby.dueDate
    : false;

  // ── 事件处理 ──

  const handleSubmit = async (payloads: CreateGrowthInput[]) => {
    if (!currentBaby?.id) return;
    await addGrowth(currentBaby.id, payloads);
    setShowModal(false);
  };

  const handleUpdateRecord = async (
    id: number,
    data: Partial<CreateGrowthInput>,
  ) => {
    await updateGrowth(id, data);
  };

  const handleDeleteRecord = async (id: number) => {
    if (!currentBaby?.id) return;
    await removeGrowth(id, currentBaby.id);
  };

  const growthTemplateId = (features.growth_alert_template_id || '').trim();

  const handleSubscribeAlert = () => {
    if (!growthTemplateId) return;
    requestSubscribeMessage([growthTemplateId])
      .then((res) => {
        if (res?.[growthTemplateId] === 'accept') {
          Taro.showToast({ title: '已订阅生长预警提醒', icon: 'success' });
        } else {
          Taro.showToast({ title: '可随时在此开启提醒', icon: 'none' });
        }
      })
      .catch(() => {
        Taro.showToast({ title: '可随时在此开启提醒', icon: 'none' });
      });
  };

  const handleRefresh = async () => {
    if (!currentBaby?.id) return;
    try {
      await Promise.allSettled([
        fetchGrowth(currentBaby.id),
        fetchAssessment(currentBaby.id),
      ]);
    } finally {
      Taro.stopPullDownRefresh();
    }
  };

  usePullDownRefresh(() => {
    if (!currentBaby?.id) {
      Taro.stopPullDownRefresh();
      return;
    }
    handleRefresh();
  });

  // ── 渲染（采用页面级原生滚动，确保 Canvas 2D 图表随页面同层滚动绝不脱框） ──
  return (
    <OrganicBackground variant="morning">
      <View className="page-growth__scroll-inner">
        {!currentBaby ? (
          <View className="page-growth__center">
            <View className="page-growth__center-icon-wrap">
              <OrganicIcon name="sprout" size={34} color="#D96B58" />
            </View>
            <Text className="page-growth__center-text">
              请先添加或选择宝宝
            </Text>
          </View>
        ) : (
          <>
            {/* ════ 宝宝信息卡片 ════ */}
            <OrganicCard
              variant="default"
              style={{ margin: '16px 16px 0' }}
            >
              <Text className="page-growth__baby-name">
                {currentBaby.name}
              </Text>
              <Text className="page-growth__baby-meta">
                {currentBaby.gender === '男' ? '男宝宝' : '女宝宝'}
                {isPremature ? ' \u2022 早产儿' : ''}
              </Text>
            </OrganicCard>

            {/* ════ 分级预警、综合风险与趋势预测卡片 ════ */}
            <GrowthAlertPanel
              assessment={currentAssessment}
              activeMetric={metric}
              recordCount={currentRecords.length}
              loading={assessmentLoading}
              error={assessmentError}
              narrativeLoading={narrativeLoading}
              showNarrativeAction={canShowGrowthNarrative(featuresLoaded, features.ai_qa)}
              onRetry={() => {
                if (currentBaby?.id) {
                  void fetchAssessment(currentBaby.id);
                }
              }}
              onRequestNarrative={() => {
                if (currentBaby?.id) {
                  void fetchAssessment(currentBaby.id, { withNarrative: true });
                }
              }}
              onOpenFeeding={() => setShowFeedingModal(true)}
              onOpenDevelopment={() => setShowDevModal(true)}
              onSubscribeAlert={growthTemplateId ? handleSubscribeAlert : undefined}
            />

            {/* ════ 视图切换 ════ */}
            <View className="page-growth__view-switch">
              <View
                className={`page-growth__view-tab${viewMode === 'chart' ? ' page-growth__view-tab--active' : ''}`}
                onClick={() => setViewMode('chart')}
                hoverClass="page-growth__view-tab--pressed"
              >
                <OrganicIcon
                  name="trend"
                  size={15}
                  color={viewMode === 'chart' ? '#C96453' : '#786B66'}
                />
                <Text
                  className={`page-growth__view-tab-text${viewMode === 'chart' ? ' page-growth__view-tab-text--active' : ''}`}
                >
                  曲线图
                </Text>
              </View>
              <View
                className={`page-growth__view-tab${viewMode === 'list' ? ' page-growth__view-tab--active' : ''}`}
                onClick={() => setViewMode('list')}
                hoverClass="page-growth__view-tab--pressed"
              >
                <OrganicIcon
                  name="list"
                  size={15}
                  color={viewMode === 'list' ? '#C96453' : '#786B66'}
                />
                <Text
                  className={`page-growth__view-tab-text${viewMode === 'list' ? ' page-growth__view-tab-text--active' : ''}`}
                >
                  记录列表
                </Text>
              </View>
            </View>

            {/* ════ 内容：曲线图 / 记录列表 ════ */}
            {viewMode === 'chart' ? (
              <GrowthChartView
                baby={currentBaby}
                metric={metric}
                records={currentRecords}
                ageType={ageType}
                forecast={currentAssessment?.forecast?.[metric] ?? null}
                forecastAxisUnit={currentAssessment?.standard?.axisUnit}
                onMetricChange={setMetric}
                onAgeTypeChange={isPremature ? setAgeType : undefined}
                loading={loading}
                onRefresh={handleRefresh}
              />
            ) : (
              <GrowthRecordList
                records={currentRecords}
                loading={loading}
                onUpdate={handleUpdateRecord}
                onDelete={handleDeleteRecord}
                onRefresh={handleRefresh}
              />
            )}

            {/* ════ 添加记录按钮 ════ */}
            <View
              className="page-growth__add-btn"
              onClick={() => setShowModal(true)}
              hoverClass="page-growth__add-btn--pressed"
            >
              <Text className="page-growth__add-btn-text">
                + 添加成长记录
              </Text>
            </View>

            {/* 底部留白 */}
            <View className="page-growth__bottom-spacer" />
          </>
        )}
      </View>

      {/* ════ 添加记录弹窗 ════ */}
      <GrowthRecordModal
        visible={showModal}
        onClose={() => setShowModal(false)}
        onSubmit={handleSubmit}
      />

      {/* ════ 今日喂养与发育评估快捷录入弹窗 ════ */}
      {currentBaby?.id && (
        <>
          <FeedingLogModal
            visible={showFeedingModal}
            babyId={currentBaby.id}
            onClose={() => setShowFeedingModal(false)}
            onSaved={() => {
              void fetchAssessment(currentBaby.id);
            }}
          />
          <DevelopmentModal
            visible={showDevModal}
            babyId={currentBaby.id}
            onClose={() => setShowDevModal(false)}
            onSaved={() => {
              void fetchAssessment(currentBaby.id);
            }}
          />
        </>
      )}
    </OrganicBackground>
  );
}
