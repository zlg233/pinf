export type CareRiskLevel = 'green' | 'orange' | 'red';
export type CareStageCode = 'S1' | 'S2' | 'S3' | 'S4';
export type NutritionRiskCategory = 'high' | 'medium' | 'low';
export type FeedingMode = 'breast_milk' | 'fortified_breast_milk' | 'mixed' | 'formula';
export type FortificationPlan = 'hmf_full' | 'hmf_half' | 'pdf' | 'none';

export interface BabyCareProfile {
  id?: number;
  babyId: number;
  birthWeightG?: number | null;
  birthLengthCm?: number | null;
  birthHeadCm?: number | null;
  dischargeDate?: string | null;
  dischargeWeightG?: number | null;
  nutritionRiskLevel?: NutritionRiskCategory | null;
  feedingMode?: FeedingMode | null;
  fortificationPlan?: FortificationPlan | null;
  complications: string[];
  capabilities: Record<string, boolean>;
  consecutiveNormalAssessments?: number;
  note?: string | null;
}

export interface UpsertBabyCareProfileInput {
  birthWeightG?: number | null;
  birthLengthCm?: number | null;
  birthHeadCm?: number | null;
  dischargeDate?: string | null;
  dischargeWeightG?: number | null;
  nutritionRiskLevel?: NutritionRiskCategory | '' | null;
  feedingMode?: FeedingMode | '' | null;
  fortificationPlan?: FortificationPlan | '' | null;
  complications?: string[];
  capabilities?: Record<string, boolean>;
  note?: string | null;
}

export interface CarePlanCheckinInput {
  temperatureC?: number;
  respiratoryRate?: number;
  breathingIssue?: string;
  mentalState?: string;
  dailyMilkMl?: number;
  milkDropPercent?: number;
  refusedMealsCount?: number;
  feedingDurationMinutes?: number;
  feedingPallorOrSweating?: boolean;
  suckingIssue?: string;
  chokingPerWeek?: number;
  chokingWithCyanosis?: boolean;
  vomitingIssue?: string;
  wetDiapersPerDay?: number;
  dehydrationSigns?: boolean;
  skinIssue?: string;
  percentileShift?: string;
}

export interface CarePlanWeeklyFocus {
  feedingObservation: string;
  growthMonitoring: string;
  homeCareTasks: string;
  riskObservation: string;
  followUpAdvice: string;
}

export interface CarePlanStageColumns {
  feedingGoal: string;
  milkVolumeAndFrequency: string;
  milkTypeAndFortification: string;
  feedingSkills: string;
  growthMonitoring: string;
  riskSelfCheckAndAiRule: string;
}

export interface CarePlanTaskItem {
  id: string;
  title: string;
  standard: string;
  temporary?: boolean;
}

export interface TriggeredRiskSignal {
  level: 'orange' | 'red';
  code: string;
  title: string;
  action: string;
}

export interface CarePlanEmergencyGuidance {
  headline: string;
  departments: string[];
  bringList: string[];
  transitNotes: string[];
  triggeredRedSignals: TriggeredRiskSignal[];
}

export interface CarePlanAgeMetrics {
  isPremature: boolean;
  useCorrectedAge: boolean;
  birthGestationalWeeks?: number | null;
  correctedGestationalWeeks: number;
  actualMonths: number;
  actualDays: number;
  actualText: string;
  correctedMonths: number;
  correctedDays: number;
  correctedText: string;
  effectiveMonths: number;
  effectiveDays: number;
}

export interface CarePlanEvaluationContent {
  templateVersion: string;
  age: CarePlanAgeMetrics;
  nutritionRiskCategory: NutritionRiskCategory;
  stageCode: CareStageCode;
  stageName: string;
  stageAgeLabel: string;
  calendarStageCode: CareStageCode;
  stageDeferred: boolean;
  stageDeferredReason?: string | null;
  riskLevel: CareRiskLevel;
  pauseRoutinePlan: boolean;
  reviewDueHours?: number | null;
  triggeredSignals: TriggeredRiskSignal[];
  emergencyGuidance?: CarePlanEmergencyGuidance | null;
  metrics: {
    latestWeightKg?: number | null;
    latestHeightCm?: number | null;
    latestHeadCm?: number | null;
    weightGainGPerDay?: number | null;
    weightGainGPerWeek?: number | null;
    weightGainGPerKgDay?: number | null;
    headGainCmPerWeek?: number | null;
    growthStandard: string;
    recommendedDailyMilkMl?: {
      min: number;
      max: number;
      fortifiedMax: number;
      safetyCap: number;
      frequency: string;
    } | null;
  };
  weeklyFocus: CarePlanWeeklyFocus;
  stageColumns: CarePlanStageColumns;
  sleepReference: {
    totalHours: string;
    nightHours: string;
    naps: string;
    note: string;
  };
  dailyTasks: CarePlanTaskItem[];
  weeklyTasks: CarePlanTaskItem[];
  aiGenerated: boolean;
}

export interface CarePlanRecord {
  id: number;
  userId: number;
  subjectType: 'baby' | 'mother';
  subjectId: number;
  stageCode: CareStageCode;
  riskLevel: CareRiskLevel;
  nutritionRiskCategory?: NutritionRiskCategory | null;
  pauseRoutinePlan: boolean;
  aiGenerated: boolean;
  inputSnapshot: Record<string, any>;
  planContent: CarePlanEvaluationContent;
  reviewDueAt?: string | null;
  isActive: boolean;
  createdAt: string;
}

export interface CareTaskLogRecord {
  id: number;
  planId: number;
  taskCode: string;
  periodKey: string;
  completed: boolean;
  recordValue?: string | null;
  completedAt: string;
}

export interface CareTaskProgress {
  dailyPeriodKey: string;
  weeklyPeriodKey: string;
  dailyCompletedCount: number;
  dailyTotalCount: number;
  weeklyCompletedCount: number;
  weeklyTotalCount: number;
  taskLogs: Record<string, CareTaskLogRecord>;
}

export interface CurrentCarePlanData {
  hasProfile: boolean;
  profile: BabyCareProfile | null;
  age: CarePlanAgeMetrics;
  plan: CarePlanRecord | null;
  isReviewOverdue: boolean;
  taskProgress: CareTaskProgress | null;
}
