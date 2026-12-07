import type { CareRiskLevel, CareTaskProgress, NutritionRiskCategory } from '@/types/carePlan';

export interface RiskBadgeMeta {
  label: string;
  shortLabel: string;
  tone: 'success' | 'warning' | 'danger';
  icon: string;
  summary: string;
}

export function getRiskBadgeMeta(riskLevel: CareRiskLevel): RiskBadgeMeta {
  if (riskLevel === 'red') {
    return {
      label: '红色急症 · 立即就医',
      shortLabel: '立即就医',
      tone: 'danger',
      icon: '🚨',
      summary: '检测到红色就医信号，已暂停常规计划，请立即前往儿科或新生儿科就诊。',
    };
  }
  if (riskLevel === 'orange') {
    return {
      label: '橙色关注 · 48h 强化指导',
      shortLabel: '48h强化关注',
      tone: 'warning',
      icon: '⚠️',
      summary: '建议按强化指导调整喂养与护理，完成 3 天喂养日记并在 48 小时内复评。',
    };
  }
  return {
    label: '绿色平稳 · 居家常规照护',
    shortLabel: '居家常规',
    tone: 'success',
    icon: '🌿',
    summary: '当前指标在参考区间内，按本阶段日常与每周任务稳定执行即可。',
  };
}

export function formatNutritionRiskLabel(category?: NutritionRiskCategory | null): string {
  if (category === 'high') return '高危随访管理';
  if (category === 'medium') return '中危营养管理';
  return '低危常规管理';
}

export function formatTaskCompletionLabel(progress?: CareTaskProgress | null): string {
  if (!progress) return '点击生成专属计划';
  return `今日打卡 ${progress.dailyCompletedCount}/${progress.dailyTotalCount} · 本周 ${progress.weeklyCompletedCount}/${progress.weeklyTotalCount}`;
}

export interface StageCapabilityOption {
  key: 'can_feed_100ml_3h' | 'can_sit_and_no_tongue_thrust' | 'can_self_feed_3_meals';
  label: string;
  hint: string;
}

export function getStageCapabilityOption(effectiveMonths: number): StageCapabilityOption | null {
  if (effectiveMonths >= 12) {
    return {
      key: 'can_self_feed_3_meals',
      label: '已能自主抓食并适应一日三餐辅食',
      hint: '用于判断 S3→S4 幼儿期切换；若尚未具备，将按医学规则保持 S3 方案并延后 2 周复评。',
    };
  }
  if (effectiveMonths >= 6) {
    return {
      key: 'can_sit_and_no_tongue_thrust',
      label: '已能扶坐稳、抬头稳且挺舌反射消失',
      hint: '用于判断 S2→S3 辅食期切换；若尚未具备，将保持 S2 方案并延后 2 周复评。',
    };
  }
  if (effectiveMonths >= 3) {
    return {
      key: 'can_feed_100ml_3h',
      label: '已能稳定完成单次 100 mL 喂养且间隔达 3 小时',
      hint: '用于判断 S1→S2 节律期切换；若尚未具备，将保持 S1 方案并延后 2 周复评。',
    };
  }
  return null;
}
