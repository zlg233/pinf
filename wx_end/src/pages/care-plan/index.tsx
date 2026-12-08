import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { View, Text, ScrollView, Input as TaroInput, Picker } from '@tarojs/components';
import Taro, { useDidShow } from '@tarojs/taro';

import { OrganicBackground } from '@/components/ui/OrganicBackground';
import { OrganicCard, OrganicCardHeader } from '@/components/ui/OrganicCard';
import { OrganicButton } from '@/components/ui/OrganicButton';
import { OrganicIcon, type OrganicIconName } from '@/components/ui/OrganicIcon';
import { Modal } from '@/components/ui/Modal';
import {
  generateBabyCarePlan,
  getCurrentBabyCarePlan,
  saveBabyCareProfile,
  toggleCarePlanTask,
} from '@/services/api/carePlan';
import {
  formatNutritionRiskLabel,
  getCarePlanTabs,
  getRiskBadgeMeta,
  getStageCapabilityOption,
  splitCarePlanPoints,
  type CarePlanTabKey,
} from '@/domain/carePlan/presenter';
import { useBabyStore } from '@/store/babyStore';
import { notify } from '@/utils/feedback';
import type {
  CarePlanCheckinInput,
  CarePlanStageColumns,
  CarePlanTaskItem,
  CarePlanWeeklyFocus,
  CurrentCarePlanData,
  FeedingMode,
  FortificationPlan,
} from '@/types/carePlan';

import './index.scss';

const FEEDING_MODES: Array<{ value: FeedingMode; label: string }> = [
  { value: 'breast_milk', label: '纯母乳' },
  { value: 'fortified_breast_milk', label: '强化母乳' },
  { value: 'mixed', label: '混合喂养' },
  { value: 'formula', label: '配方奶' },
];

const FORTIFICATION_OPTIONS: Array<{ value: FortificationPlan; label: string }> = [
  { value: 'hmf_full', label: '母乳强化剂(全量)' },
  { value: 'hmf_half', label: '母乳强化剂(半量)' },
  { value: 'pdf', label: '早产/过渡配方' },
  { value: 'none', label: '当前未强化' },
];

const COMPLICATION_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'bpd', label: 'BPD 慢性肺病' },
  { value: 'rop_3_plus', label: 'ROP 眼底病变(Ⅲ期+)' },
  { value: 'severe_brain_injury', label: '脑损伤病史' },
];

const FOCUS_META: Array<{
  key: keyof CarePlanWeeklyFocus;
  icon: OrganicIconName;
  iconColor: string;
  iconBg: string;
  title: string;
}> = [
  { key: 'feedingObservation', icon: 'heart', iconColor: '#D96B58', iconBg: '#FFF1EE', title: '喂养观察' },
  { key: 'growthMonitoring', icon: 'trend', iconColor: '#D48A47', iconBg: '#FFF6EB', title: '生长监测' },
  { key: 'homeCareTasks', icon: 'sprout', iconColor: '#4B9B6E', iconBg: '#EFF9F3', title: '家庭照护重点' },
  { key: 'riskObservation', icon: 'shield', iconColor: '#4B89A6', iconBg: '#EEF7FB', title: '风险观察' },
  { key: 'followUpAdvice', icon: 'calendar', iconColor: '#8B6BB8', iconBg: '#F6F2FC', title: '随访与疫苗建议' },
];

const COLUMN_META: Array<{
  key: keyof CarePlanStageColumns;
  title: string;
}> = [
  { key: 'feedingGoal', title: '1. 阶段喂养目标' },
  { key: 'milkVolumeAndFrequency', title: '2. 奶量与喂养频次' },
  { key: 'milkTypeAndFortification', title: '3. 乳类选择与强化时限' },
  { key: 'feedingSkills', title: '4. 喂养姿势与实操技巧' },
  { key: 'growthMonitoring', title: '5. 体格生长监测规范' },
  { key: 'riskSelfCheckAndAiRule', title: '6. 风险自查与升级原则' },
];

export default function CarePlanPage() {
  const { currentBaby, initialize } = useBabyStore();
  const [state, setState] = useState<CurrentCarePlanData | null>(null);
  const [loading, setLoading] = useState(true);
  const [backgroundUpdating, setBackgroundUpdating] = useState(false);
  const [toastBubble, setToastBubble] = useState<{
    text: string;
    tone: 'success' | 'danger' | 'info';
    targetTab?: CarePlanTabKey;
  } | null>(null);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [activeTab, setActiveTab] = useState<CarePlanTabKey>('daily');

  const showBubble = useCallback(
    (
      text: string,
      tone: 'success' | 'danger' | 'info' = 'success',
      targetTab?: CarePlanTabKey
    ) => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      setToastBubble({ text, tone, targetTab });
      toastTimerRef.current = setTimeout(() => {
        setToastBubble(null);
      }, 4500);
    },
    []
  );

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  // Modals
  const [showProfileModal, setShowProfileModal] = useState(false);
  const [showCheckinModal, setShowCheckinModal] = useState(false);

  // Profile form state
  const [birthWeightG, setBirthWeightG] = useState('');
  const [dischargeDate, setDischargeDate] = useState('');
  const [feedingMode, setFeedingMode] = useState<FeedingMode>('fortified_breast_milk');
  const [fortificationPlan, setFortificationPlan] = useState<FortificationPlan>('none');
  const [complications, setComplications] = useState<string[]>([]);
  const [capabilityMet, setCapabilityMet] = useState<boolean>(true);

  // Quick 30-second Check-in form state
  const [feedDurationTier, setFeedDurationTier] = useState<'normal' | 'slow' | 'exhausted'>('normal');
  const [suckingTier, setSuckingTier] = useState<'normal' | 'weak'>('normal');
  const [diaperTier, setDiaperTier] = useState<'normal' | 'low' | 'very_low'>('normal');
  const [chokeVomitTier, setChokeVomitTier] = useState<'normal' | 'orange' | 'red'>('normal');
  const [vitalTier, setVitalTier] = useState<'normal' | 'orange' | 'red'>('normal');

  const syncProfileForm = useCallback((data: CurrentCarePlanData) => {
    const prof = data.profile;
    if (prof) {
      setBirthWeightG(prof.birthWeightG ? String(prof.birthWeightG) : '');
      setDischargeDate(prof.dischargeDate || '');
      setFeedingMode((prof.feedingMode as FeedingMode) || 'fortified_breast_milk');
      setFortificationPlan((prof.fortificationPlan as FortificationPlan) || 'none');
      setComplications(prof.complications || []);
      const capOpt = getStageCapabilityOption(data.age.effectiveMonths);
      if (capOpt && prof.capabilities && capOpt.key in prof.capabilities) {
        setCapabilityMet(Boolean(prof.capabilities[capOpt.key]));
      } else {
        setCapabilityMet(true);
      }
    }
  }, []);

  const loadPlan = useCallback(async () => {
    if (!currentBaby?.id) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await getCurrentBabyCarePlan(currentBaby.id, { auto: 1 });
      setState(res);
      syncProfileForm(res);
    } catch {
      notify('加载护理计划失败，请稍后重试');
    } finally {
      setLoading(false);
    }
  }, [currentBaby?.id, syncProfileForm]);

  useDidShow(() => {
    if (!currentBaby) {
      initialize().catch(() => {});
    }
  });

  useEffect(() => {
    loadPlan();
  }, [loadPlan]);

  const capabilityOption = useMemo(
    () => (state ? getStageCapabilityOption(state.age.effectiveMonths) : null),
    [state]
  );

  const handleToggleComplication = (code: string) => {
    setComplications((prev) =>
      prev.includes(code) ? prev.filter((item) => item !== code) : [...prev, code]
    );
  };

  const handleSaveProfileAndRegenerate = async () => {
    if (!currentBaby?.id || backgroundUpdating) return;
    // 立即关闭弹窗，转入后台静默保存并更新计划
    setShowProfileModal(false);
    setBackgroundUpdating(true);
    try {
      const capabilities: Record<string, boolean> = {};
      if (capabilityOption) {
        capabilities[capabilityOption.key] = capabilityMet;
      }
      const savedProfile = await saveBabyCareProfile(currentBaby.id, {
        birthWeightG: birthWeightG.trim() ? Number(birthWeightG.trim()) : null,
        dischargeDate: dischargeDate || null,
        feedingMode,
        fortificationPlan,
        complications,
        capabilities,
      });
      const generated = await generateBabyCarePlan(currentBaby.id, { checkin: {} });
      setState((prev) =>
        prev
          ? {
              ...prev,
              hasProfile: true,
              profile: savedProfile.profile,
              age: savedProfile.age,
              plan: generated.plan,
              taskProgress: generated.taskProgress,
              isReviewOverdue: false,
            }
          : prev
      );
      showBubble('护理档案已保存 · 点击查看本周重点 ›', 'success', 'focus');
    } catch {
      showBubble('后台更新失败，请稍后重试', 'danger');
    } finally {
      setBackgroundUpdating(false);
    }
  };

  const handleGenerateFromCheckin = async () => {
    if (!currentBaby?.id || backgroundUpdating) return;
    // 立即关闭问卷弹窗，后台静默生成，避免长时间阻塞等待
    setShowCheckinModal(false);
    setBackgroundUpdating(true);
    try {
      const checkin: CarePlanCheckinInput = {
        feedingDurationMinutes:
          feedDurationTier === 'exhausted' ? 45 : feedDurationTier === 'slow' ? 35 : 22,
        feedingPallorOrSweating: feedDurationTier === 'exhausted',
        suckingIssue: suckingTier === 'weak' ? 'weak_or_intermittent' : '',
        wetDiapersPerDay: diaperTier === 'very_low' ? 3 : diaperTier === 'low' ? 5 : 7,
        dehydrationSigns: diaperTier === 'very_low',
        chokingPerWeek: chokeVomitTier === 'red' ? 2 : chokeVomitTier === 'orange' ? 1 : 0,
        vomitingIssue:
          chokeVomitTier === 'red'
            ? 'bile_or_blood'
            : chokeVomitTier === 'orange'
              ? 'frequent_large'
              : '',
        temperatureC: vitalTier === 'red' ? 38.0 : vitalTier === 'orange' ? 37.4 : 36.8,
        refusedMealsCount: vitalTier === 'red' ? 2 : 0,
        mentalState:
          vitalTier === 'red' ? 'hard_to_wake' : vitalTier === 'orange' ? 'drowsy_but_wakable' : '',
      };

      const generated = await generateBabyCarePlan(currentBaby.id, { checkin });
      setState((prev) =>
        prev
          ? {
              ...prev,
              plan: generated.plan,
              taskProgress: generated.taskProgress,
              isReviewOverdue: false,
            }
          : prev
      );
      if (generated.plan.riskLevel === 'red') {
        showBubble('检测到红色预警，请立即查看就医指引', 'danger');
      } else {
        showBubble(
          generated.plan.aiGenerated
            ? 'AI 计划已更新 · 点击查看本周重点 ›'
            : '本周计划已更新 · 点击查看本周重点 ›',
          'success',
          'focus'
        );
      }
    } catch {
      showBubble('计划更新失败，请稍后重试', 'danger');
    } finally {
      setBackgroundUpdating(false);
    }
  };

  const handleToggleTask = async (task: CarePlanTaskItem) => {
    const plan = state?.plan;
    const progress = state?.taskProgress;
    if (!plan || !progress) return;

    const currentDone = Boolean(progress.taskLogs[task.id]?.completed);
    const nextDone = !currentDone;

    try {
      const res = await toggleCarePlanTask(plan.id, {
        taskCode: task.id,
        completed: nextDone,
      });
      setState((prev) => (prev ? { ...prev, taskProgress: res.taskProgress } : prev));
    } catch {
      notify('打卡更新失败，请重试');
    }
  };

  if (!currentBaby) {
    return (
      <OrganicBackground variant="morning">
        <View className="care-plan__inner">
          <OrganicCard shadow>
            <OrganicCardHeader title="尚未选择宝宝" subtitle="请先在首页添加早产儿宝宝基础信息" />
            <OrganicButton
              title="返回首页添加宝宝"
              onPress={() => Taro.switchTab({ url: '/pages/index/index' })}
            />
          </OrganicCard>
        </View>
      </OrganicBackground>
    );
  }

  const plan = state?.plan;
  const content = plan?.planContent;
  const progress = state?.taskProgress;
  const riskMeta = getRiskBadgeMeta(plan?.riskLevel || 'green');
  const milkRef = content?.metrics?.recommendedDailyMilkMl;

  return (
    <OrganicBackground variant={plan?.riskLevel === 'red' ? 'sunset' : 'morning'}>
      {/* ── 后台静默更新 / 完成小气泡提醒 ── */}
      {(backgroundUpdating || toastBubble) && (
        <View
          className={`care-plan__floating-bubble${
            toastBubble?.tone === 'danger'
              ? ' care-plan__floating-bubble--danger'
              : backgroundUpdating
                ? ' care-plan__floating-bubble--updating'
                : ' care-plan__floating-bubble--success'
          }`}
          onClick={() => {
            if (backgroundUpdating) return;
            if (toastBubble?.targetTab) {
              setActiveTab(toastBubble.targetTab);
            }
            setToastBubble(null);
          }}
        >
          {backgroundUpdating ? (
            <>
              <View className="care-plan__bubble-spinner" />
              <Text className="care-plan__floating-bubble-text">
                正在后台更新 AI 护理计划，可先浏览页面...
              </Text>
            </>
          ) : (
            <>
              <OrganicIcon
                name="sparkles"
                size={14}
                color={toastBubble?.tone === 'danger' ? '#C0392B' : '#FFFFFF'}
              />
              <Text
                className={`care-plan__floating-bubble-text${
                  toastBubble?.tone === 'danger' ? ' care-plan__floating-bubble-text--danger' : ''
                }`}
              >
                {toastBubble?.text}
              </Text>
            </>
          )}
        </View>
      )}
      <ScrollView scrollY className="care-plan__scroll">
        <View className="care-plan__inner">
          {loading || !content ? (
            <View className="care-plan__loading">
              <Text className="care-plan__loading-text">正在评估宝宝发育与专属护理方案...</Text>
            </View>
          ) : (
            <>
              {/* ── 首次建档温和引导 ── */}
              {!state?.hasProfile && (
                <View className="care-plan__banner care-plan__banner--info" onClick={() => setShowProfileModal(true)}>
                  <Text className="care-plan__banner-title">建议补充早产儿出院建档（仅需 1 次） ›</Text>
                  <Text className="care-plan__banner-desc">
                    填写出生体重、喂养方式与强化方案后，系统能为您更精准地核算强化时限与随访频次。
                  </Text>
                </View>
              )}

              {/* ── 8.6 阶段能力优先延后提示 ── */}
              {content.stageDeferred && content.stageDeferredReason && (
                <View className="care-plan__banner care-plan__banner--warn">
                  <Text className="care-plan__banner-title">按能力优先原则维持 {content.stageCode} 阶段</Text>
                  <Text className="care-plan__banner-desc">{content.stageDeferredReason}</Text>
                </View>
              )}

              {/* ── 顶部宝宝阶段总览卡 ── */}
              <OrganicCard shadow style={{ marginBottom: '12px' }}>
                <View className="care-plan__hero-top">
                  <View className="care-plan__hero-title-wrap">
                    <Text className="care-plan__hero-name">{currentBaby.name} 的专属护理计划</Text>
                    <Text className="care-plan__hero-age">
                      矫正月龄：{content.age.correctedText}（实际 {content.age.actualText}）
                    </Text>
                  </View>
                  <View className={`care-plan__risk-pill care-plan__risk-pill--${riskMeta.tone}`}>
                    <Text
                      className={`care-plan__risk-pill-text${
                        riskMeta.tone === 'danger' ? ' care-plan__risk-pill-text--danger' : ''
                      }`}
                    >
                      {riskMeta.icon} {riskMeta.shortLabel}
                    </Text>
                  </View>
                </View>

                <View className="care-plan__tags">
                  <View className="care-plan__tag">
                    <Text className="care-plan__tag-text">
                      {content.stageCode} · {content.stageName}（{content.stageAgeLabel}）
                    </Text>
                  </View>
                  <View className="care-plan__tag">
                    <Text className="care-plan__tag-text">
                      {formatNutritionRiskLabel(content.nutritionRiskCategory)}
                    </Text>
                  </View>
                  <View className="care-plan__tag">
                    <Text className="care-plan__tag-text">
                      {plan?.aiGenerated ? '✨ AI 个性化定制' : '📋 医学标准核定'}
                    </Text>
                  </View>
                </View>

                {/* 核心参考奶量与增重指标 */}
                <View className="care-plan__metrics-grid">
                  <View className="care-plan__metric-box">
                    <Text className="care-plan__metric-label">每日参考总奶量</Text>
                    <Text className="care-plan__metric-val">
                      {milkRef ? `${milkRef.min}–${milkRef.max} mL` : '按需核定'}
                    </Text>
                    <Text className="care-plan__metric-sub">
                      {milkRef ? `安全上限 ≤${milkRef.safetyCap} mL/天` : '录入体重后自动计算'}
                    </Text>
                  </View>
                  <View className="care-plan__metric-box">
                    <Text className="care-plan__metric-label">近期周增重趋势</Text>
                    <Text className="care-plan__metric-val">
                      {content.metrics.weightGainGPerWeek != null
                        ? `${content.metrics.weightGainGPerWeek} g/周`
                        : content.metrics.latestWeightKg != null
                          ? `${content.metrics.latestWeightKg} kg`
                          : '待记录体重'}
                    </Text>
                    <Text className="care-plan__metric-sub">{content.metrics.growthStandard}</Text>
                  </View>
                </View>

                <View className="care-plan__hero-actions" style={{ marginTop: '14px' }}>
                  <View
                    className={`care-plan__hero-btn${backgroundUpdating ? ' care-plan__hero-btn--disabled' : ''}`}
                    onClick={() => !backgroundUpdating && setShowProfileModal(true)}
                  >
                    <Text className="care-plan__hero-btn-text">护理建档</Text>
                  </View>
                  <View
                    className={`care-plan__hero-btn care-plan__hero-btn--primary${
                      backgroundUpdating ? ' care-plan__hero-btn--disabled' : ''
                    }`}
                    onClick={() => !backgroundUpdating && setShowCheckinModal(true)}
                  >
                    <Text className="care-plan__hero-btn-text care-plan__hero-btn-text--primary">
                      {backgroundUpdating ? '后台更新中...' : '近况自查 · 更新计划'}
                    </Text>
                  </View>
                </View>
              </OrganicCard>

              {/* ── 红色急症熔断指引卡（最高优先级） ── */}
              {content.riskLevel === 'red' && content.emergencyGuidance && (
                <View className="care-plan__banner care-plan__banner--danger">
                  <Text className="care-plan__banner-title care-plan__banner-title--danger">
                    🚨 {content.emergencyGuidance.headline}
                  </Text>
                  {content.emergencyGuidance.triggeredRedSignals.map((sig) => (
                    <View key={sig.code} className="care-plan__signal-item">
                      <Text className="care-plan__signal-title care-plan__signal-title--red">
                        • {sig.title}
                      </Text>
                      <Text className="care-plan__signal-action">{sig.action}</Text>
                    </View>
                  ))}
                  <View className="care-plan__list-block">
                    <Text className="care-plan__list-heading">建议就诊科室：</Text>
                    <Text className="care-plan__list-line">
                      {content.emergencyGuidance.departments.join(' / ')}
                    </Text>
                  </View>
                  <View className="care-plan__list-block">
                    <Text className="care-plan__list-heading">就诊请携带：</Text>
                    {content.emergencyGuidance.bringList.map((line, idx) => (
                      <Text key={idx} className="care-plan__list-line">
                        {idx + 1}. {line}
                      </Text>
                    ))}
                  </View>
                  <View className="care-plan__list-block">
                    <Text className="care-plan__list-heading">途中照护注意：</Text>
                    {content.emergencyGuidance.transitNotes.map((line, idx) => (
                      <Text key={idx} className="care-plan__list-line">
                        • {line}
                      </Text>
                    ))}
                  </View>
                </View>
              )}

              {/* ── 橙色 48h 强化指导与随访联动卡 ── */}
              {content.riskLevel === 'orange' && (
                <View className="care-plan__banner care-plan__banner--warn">
                  <Text className="care-plan__banner-title">
                    ⚠️ 橙色强化指导（{state?.isReviewOverdue ? '已满 48h，请立即复评或就医' : '请在 48 小时内复评'}）
                  </Text>
                  {content.triggeredSignals.map((sig) => (
                    <View key={sig.code} className="care-plan__signal-item">
                      <Text className="care-plan__signal-title">• {sig.title}</Text>
                      <Text className="care-plan__signal-action">{sig.action}</Text>
                    </View>
                  ))}
                  <View style={{ marginTop: '10px' }}>
                    <OrganicButton
                      title="去预约 2 周内随访门诊"
                      size="small"
                      variant="secondary"
                      onPress={() => Taro.navigateTo({ url: '/pages/appointments/index' })}
                    />
                  </View>
                </View>
              )}

              {/* ── 主功能分区：非红色熔断期默认首屏 4-Tab 直达今日打卡；红色熔断期直接展示本周重点 ── */}
              {content.pauseRoutinePlan ? (
                <>
                  <Text className="care-plan__section-title">本周个性化照护重点</Text>
                  <View className="care-plan__focus-list">
                    {FOCUS_META.map((item) => {
                      const points = splitCarePlanPoints(content.weeklyFocus[item.key]);
                      return (
                        <OrganicCard key={item.key} shadow>
                          <View className="care-plan__focus-header">
                            <View
                              className="care-plan__focus-icon-wrap"
                              style={{ backgroundColor: item.iconBg }}
                            >
                              <OrganicIcon name={item.icon} size={16} color={item.iconColor} />
                            </View>
                            <Text className="care-plan__focus-title">{item.title}</Text>
                          </View>
                          <View className="care-plan__point-list">
                            {points.map((point, idx) => (
                              <View key={idx} className="care-plan__point-row">
                                <View className="care-plan__point-dot" />
                                <Text
                                  className={`care-plan__point-text${
                                    idx === 0 ? ' care-plan__point-text--lead' : ''
                                  }`}
                                >
                                  {point}
                                </Text>
                              </View>
                            ))}
                          </View>
                        </OrganicCard>
                      );
                    })}
                  </View>
                </>
              ) : (
                <>
                  <View className="care-plan__segmented">
                    {getCarePlanTabs(progress, Boolean(plan?.aiGenerated)).map((tab) => {
                      const isActive = activeTab === tab.key;
                      return (
                        <View
                          key={tab.key}
                          className={`care-plan__seg-item${isActive ? ' care-plan__seg-item--active' : ''}`}
                          onClick={() => setActiveTab(tab.key)}
                        >
                          <Text
                            className={`care-plan__seg-label${isActive ? ' care-plan__seg-label--active' : ''}`}
                          >
                            {tab.label}
                          </Text>
                          <Text
                            className={`care-plan__seg-badge${isActive ? ' care-plan__seg-badge--active' : ''}`}
                          >
                            {tab.badge}
                          </Text>
                        </View>
                      );
                    })}
                  </View>

                  {activeTab === 'focus' ? (
                    <View className="care-plan__focus-list">
                      {FOCUS_META.map((item) => {
                        const points = splitCarePlanPoints(content.weeklyFocus[item.key]);
                        return (
                          <OrganicCard key={item.key} shadow>
                            <View className="care-plan__focus-header">
                              <View
                                className="care-plan__focus-icon-wrap"
                                style={{ backgroundColor: item.iconBg }}
                              >
                                <OrganicIcon name={item.icon} size={16} color={item.iconColor} />
                              </View>
                              <Text className="care-plan__focus-title">{item.title}</Text>
                            </View>
                            <View className="care-plan__point-list">
                              {points.map((point, idx) => (
                                <View key={idx} className="care-plan__point-row">
                                  <View className="care-plan__point-dot" />
                                  <Text
                                    className={`care-plan__point-text${
                                      idx === 0 ? ' care-plan__point-text--lead' : ''
                                    }`}
                                  >
                                    {point}
                                  </Text>
                                </View>
                              ))}
                            </View>
                          </OrganicCard>
                        );
                      })}
                    </View>
                  ) : (
                    <OrganicCard shadow>
                      {activeTab === 'columns' ? (
                        <View>
                          {COLUMN_META.map((col) => (
                            <View key={col.key} className="care-plan__focus-item">
                              <Text className="care-plan__col-title">{col.title}</Text>
                              <View className="care-plan__point-list">
                                {splitCarePlanPoints(content.stageColumns[col.key]).map((point, idx) => (
                                  <View key={idx} className="care-plan__point-row">
                                    <View className="care-plan__point-dot" />
                                    <Text className="care-plan__point-text">{point}</Text>
                                  </View>
                                ))}
                              </View>
                            </View>
                          ))}
                          <View className="care-plan__focus-item">
                            <Text className="care-plan__col-title">7. 阶段睡眠作息参考</Text>
                            <View className="care-plan__point-list">
                              <View className="care-plan__point-row">
                                <View className="care-plan__point-dot" />
                                <Text className="care-plan__point-text">
                                  24小时总睡眠：{content.sleepReference.totalHours}（夜间 {content.sleepReference.nightHours}，白天小睡 {content.sleepReference.naps}）
                                </Text>
                              </View>
                              {content.sleepReference.note && (
                                <View className="care-plan__point-row">
                                  <View className="care-plan__point-dot" />
                                  <Text className="care-plan__point-text">{content.sleepReference.note}</Text>
                                </View>
                              )}
                            </View>
                          </View>
                        </View>
                      ) : (
                        (activeTab === 'daily' ? content.dailyTasks : content.weeklyTasks).map((task) => {
                          const done = Boolean(progress?.taskLogs[task.id]?.completed);
                          return (
                            <View
                              key={task.id}
                              className="care-plan__task-row"
                              onClick={() => handleToggleTask(task)}
                            >
                              <View
                                className={`care-plan__checkbox${done ? ' care-plan__checkbox--checked' : ''}`}
                              >
                                {done && <Text className="care-plan__checkbox-mark">✓</Text>}
                              </View>
                              <View className="care-plan__task-main">
                                <View className="care-plan__task-title-row">
                                  <Text
                                    className={`care-plan__task-title${done ? ' care-plan__task-title--done' : ''}`}
                                  >
                                    {task.title}
                                  </Text>
                                  {task.temporary && (
                                    <View className="care-plan__task-temp-badge">
                                      <Text className="care-plan__task-temp-text">48h 临时强化</Text>
                                    </View>
                                  )}
                                </View>
                                <Text className="care-plan__task-desc">{task.standard}</Text>
                              </View>
                            </View>
                          );
                        })
                      )}
                    </OrganicCard>
                  )}
                </>
              )}
            </>
          )}
        </View>
      </ScrollView>

      {/* ═══════════════════════════════════════════
          弹窗 1：早产儿专项护理建档
          ═══════════════════════════════════════════ */}
      <Modal
        visible={showProfileModal}
        onClose={() => setShowProfileModal(false)}
        title="早产儿专项护理档案"
      >
        <ScrollView scrollY className="care-plan__modal-scroll">
          <View className="care-plan__field">
            <Text className="care-plan__field-label">出生体重（克 g）</Text>
            <TaroInput
              type="number"
              className="care-plan__text-input"
              placeholder="例如 1850"
              value={birthWeightG}
              onInput={(e) => setBirthWeightG(e.detail.value)}
            />
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">出院日期（用于核查出院 2 周首次随访）</Text>
            <Picker
              mode="date"
              value={dischargeDate || '2026-11-01'}
              onChange={(e) => setDischargeDate(e.detail.value)}
            >
              <View className="care-plan__text-input">
                <Text>{dischargeDate || '点击选择出院日期'}</Text>
              </View>
            </Picker>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">当前喂养方式</Text>
            <View className="care-plan__chips">
              {FEEDING_MODES.map((opt) => (
                <View
                  key={opt.value}
                  className={`care-plan__chip${feedingMode === opt.value ? ' care-plan__chip--active' : ''}`}
                  onClick={() => setFeedingMode(opt.value)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      feedingMode === opt.value ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">当前营养强化方案（遵医嘱）</Text>
            <View className="care-plan__chips">
              {FORTIFICATION_OPTIONS.map((opt) => (
                <View
                  key={opt.value}
                  className={`care-plan__chip${
                    fortificationPlan === opt.value ? ' care-plan__chip--active' : ''
                  }`}
                  onClick={() => setFortificationPlan(opt.value)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      fortificationPlan === opt.value ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">既往高危诊断（可多选，无则不选）</Text>
            <View className="care-plan__chips">
              {COMPLICATION_OPTIONS.map((opt) => {
                const active = complications.includes(opt.value);
                return (
                  <View
                    key={opt.value}
                    className={`care-plan__chip${active ? ' care-plan__chip--active' : ''}`}
                    onClick={() => handleToggleComplication(opt.value)}
                  >
                    <Text
                      className={`care-plan__chip-text${active ? ' care-plan__chip-text--active' : ''}`}
                    >
                      {opt.label}
                    </Text>
                  </View>
                );
              })}
            </View>
          </View>

          {capabilityOption && (
            <View className="care-plan__field">
              <Text className="care-plan__field-label">阶段切换能力确认</Text>
              <View className="care-plan__chips">
                <View
                  className={`care-plan__chip${capabilityMet ? ' care-plan__chip--active' : ''}`}
                  onClick={() => setCapabilityMet(true)}
                >
                  <Text
                    className={`care-plan__chip-text${capabilityMet ? ' care-plan__chip-text--active' : ''}`}
                  >
                    已达标：{capabilityOption.label}
                  </Text>
                </View>
                <View
                  className={`care-plan__chip${!capabilityMet ? ' care-plan__chip--warn-active' : ''}`}
                  onClick={() => setCapabilityMet(false)}
                >
                  <Text
                    className={`care-plan__chip-text${!capabilityMet ? ' care-plan__chip-text--active' : ''}`}
                  >
                    暂未达标（维持上一阶段）
                  </Text>
                </View>
              </View>
              <Text className="care-plan__field-hint">{capabilityOption.hint}</Text>
            </View>
          )}

          <View className="care-plan__modal-footer">
            <OrganicButton
              title="保存档案并后台更新"
              disabled={backgroundUpdating}
              onPress={handleSaveProfileAndRegenerate}
            />
          </View>
        </ScrollView>
      </Modal>

      {/* ═══════════════════════════════════════════
          弹窗 2：30 秒近况自查 & 动态重生成计划
          ═══════════════════════════════════════════ */}
      <Modal
        visible={showCheckinModal}
        onClose={() => setShowCheckinModal(false)}
        title="宝宝近况自查 · 动态更新计划"
      >
        <ScrollView scrollY className="care-plan__modal-scroll">
          <View className="care-plan__field">
            <Text className="care-plan__field-label">1. 单次吃奶时长与体力</Text>
            <View className="care-plan__chips">
              {[
                { key: 'normal', label: '20–30分钟内顺利吃完', cls: 'care-plan__chip--active' },
                { key: 'slow', label: '>30分钟仍吃不饱(偏慢)', cls: 'care-plan__chip--warn-active' },
                { key: 'exhausted', label: '>40分钟伴苍白/出汗/气促', cls: 'care-plan__chip--danger-active' },
              ].map((opt) => (
                <View
                  key={opt.key}
                  className={`care-plan__chip${feedDurationTier === opt.key ? ` ${opt.cls}` : ''}`}
                  onClick={() => setFeedDurationTier(opt.key as any)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      feedDurationTier === opt.key ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">2. 吸吮与吞咽协调性</Text>
            <View className="care-plan__chips">
              {[
                { key: 'normal', label: '吸吮有力、吞咽协调', cls: 'care-plan__chip--active' },
                { key: 'weak', label: '吸吮无力、漏奶或吃吃停停', cls: 'care-plan__chip--warn-active' },
              ].map((opt) => (
                <View
                  key={opt.key}
                  className={`care-plan__chip${suckingTier === opt.key ? ` ${opt.cls}` : ''}`}
                  onClick={() => setSuckingTier(opt.key as any)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      suckingTier === opt.key ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">3. 每日沉甸甸的湿尿布片数</Text>
            <View className="care-plan__chips">
              {[
                { key: 'normal', label: '≥6 片（尿色淡黄）', cls: 'care-plan__chip--active' },
                { key: 'low', label: '4–5 片（尿色偏深）', cls: 'care-plan__chip--warn-active' },
                { key: 'very_low', label: '≤3 片或伴口唇干/前囟凹', cls: 'care-plan__chip--danger-active' },
              ].map((opt) => (
                <View
                  key={opt.key}
                  className={`care-plan__chip${diaperTier === opt.key ? ` ${opt.cls}` : ''}`}
                  onClick={() => setDiaperTier(opt.key as any)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      diaperTier === opt.key ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">4. 呛奶与吐奶情况</Text>
            <View className="care-plan__chips">
              {[
                { key: 'normal', label: '无呛奶 / 仅偶发少量溢奶', cls: 'care-plan__chip--active' },
                { key: 'orange', label: '本周呛奶1次 或 吐奶偏多/腹胀', cls: 'care-plan__chip--warn-active' },
                { key: 'red', label: '每周呛奶≥2次 / 呛后发绀 / 胆汁血性呕吐', cls: 'care-plan__chip--danger-active' },
              ].map((opt) => (
                <View
                  key={opt.key}
                  className={`care-plan__chip${chokeVomitTier === opt.key ? ` ${opt.cls}` : ''}`}
                  onClick={() => setChokeVomitTier(opt.key as any)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      chokeVomitTier === opt.key ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__field">
            <Text className="care-plan__field-label">5. 体温、呼吸与精神吃奶意愿</Text>
            <View className="care-plan__chips">
              {[
                { key: 'normal', label: '体温36.5–37.2℃、易唤醒、按需吃奶', cls: 'care-plan__chip--active' },
                { key: 'orange', label: '体温37.3–37.5℃ 或 略嗜睡可唤醒', cls: 'care-plan__chip--warn-active' },
                { key: 'red', label: '发热>37.5℃/<36℃ / 连续2餐拒奶 / 难唤醒 / 呼吸急促', cls: 'care-plan__chip--danger-active' },
              ].map((opt) => (
                <View
                  key={opt.key}
                  className={`care-plan__chip${vitalTier === opt.key ? ` ${opt.cls}` : ''}`}
                  onClick={() => setVitalTier(opt.key as any)}
                >
                  <Text
                    className={`care-plan__chip-text${
                      vitalTier === opt.key ? ' care-plan__chip-text--active' : ''
                    }`}
                  >
                    {opt.label}
                  </Text>
                </View>
              ))}
            </View>
          </View>

          <View className="care-plan__modal-footer">
            <OrganicButton
              title="提交并后台更新计划"
              disabled={backgroundUpdating}
              onPress={handleGenerateFromCheckin}
            />
          </View>
        </ScrollView>
      </Modal>
    </OrganicBackground>
  );
}
