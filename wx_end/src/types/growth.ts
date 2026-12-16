export type GrowthMetric = 'weight' | 'height' | 'head';

export interface GrowthRecord {
  id: number;
  metric: GrowthMetric;
  value: number;
  unit: string;
  recordedAt: string; // ISO string
  note?: string;
}

export interface CreateGrowthInput {
  metric: GrowthMetric;
  value: number;
  unit: string;
  recordedAt?: string;
  note?: string;
}

export interface UpdateGrowthInput {
  metric?: GrowthMetric;
  value?: number;
  unit?: string;
  recordedAt?: string;
  note?: string;
}

// ---------------------------------------------------------------------------
// 评估与预警（对应后端 backend/routes/growth_alert.py）
// ---------------------------------------------------------------------------

/** 黄/橙/红三级预警；green 表示未触发任何规则。 */
export type GrowthAlertLevel = 'green' | 'yellow' | 'orange' | 'red';

/** 生长 × 喂养 × 发育 融合后的综合风险。 */
export type GrowthRiskLevel = 'normal' | 'watch' | 'high';

export interface GrowthProfile {
  isPremature: boolean;
  gestationalWeeks: number | null;
  gestationalWeeksEstimated: boolean;
  actualMonths: number;
  correctedMonths: number;
  pmaWeeks: number;
}

export interface GrowthStandardInfo {
  standard: 'who' | 'fenton';
  standardLabel: string;
  /** corrected：横轴用矫正月龄/矫正胎龄；actual：用实际月龄。 */
  axis: 'corrected' | 'actual';
  axisUnit: string;
  axisLabel: string;
  note: string;
  /** 标准数据自检不通过时的降级信息，例如 Fenton 参数异常退回 WHO。 */
  fallback?: { from: string; reason?: string } | null;
  health?: Record<string, { usable: boolean; issueCount: number }>;
}

export interface GrowthSeriesPoint {
  /** 标准横轴坐标：WHO 为月龄，Fenton 为胎龄周。 */
  x: number;
  value: number;
  z: number | null;
  date: string;
  /** 疑似测量误差的点仍在曲线上，但不参与分级判定。 */
  usable?: boolean;
  flags?: string[];
}

export interface GrowthMetricLatest {
  x: number;
  value: number;
  z: number | null;
  percentile: number | null;
  band: string;
  bandColor: string;
  recordedAt: string;
}

export interface GrowthMetricBlock {
  label: string;
  unit: string;
  count: number;
  latest: GrowthMetricLatest | null;
  series: GrowthSeriesPoint[];
  zSeries: number[];
  trend: string;
}

export interface GrowthAlertReason {
  code: string;
  level: GrowthAlertLevel;
  levelLabel: string;
  metric: string;
  metricLabel: string;
  title: string;
  detail: string;
  evidence?: Record<string, unknown>;
}

export interface GrowthAlert {
  level: GrowthAlertLevel;
  levelLabel: string;
  color: string;
  /** 数据点不足时会降级，前端可据此弱化提示。 */
  confidence: 'high' | 'medium' | 'none' | string;
  reasons: GrowthAlertReason[];
  dataNotes: string[];
  triggeredCodes: string[];
}

export interface GrowthRisk {
  level: GrowthRiskLevel;
  label: string;
  color: string;
  score: number;
  breakdown: Record<string, number>;
  matchedRule: string;
  explanation: string;
  growthAlertLevel: GrowthAlertLevel;
}

export interface GrowthForecastPoint {
  week: number;
  x: number;
  z: number;
  zLow: number;
  zHigh: number;
  value: number;
  valueLow: number;
  valueHigh: number;
  date: string;
}

export interface GrowthForecast {
  metric: string;
  metricLabel: string;
  horizonWeeks: number;
  method: string;
  currentZ: number | null;
  currentValue: number | null;
  slopePerWeek: number;
  r2: number;
  residualSd: number;
  trendLabel: string;
  verdict: string;
  points: GrowthForecastPoint[];
  notes: string[];
}

export interface GrowthCoverageRange {
  label: string;
  min: number;
  max: number;
  unit: string;
  rangeText: string;
}

export interface GrowthCoverageMetric {
  total: number;
  covered: number;
  outOfCoverage: number;
  outOfCoverageDates: string[];
}

export interface GrowthCoverage {
  standard: string;
  axisUnit: string;
  ranges: Record<string, GrowthCoverageRange>;
  byMetric: Record<string, GrowthCoverageMetric>;
  warnings: string[];
  /** 有记录落在标准覆盖范围外时为 true，提示「这些点未参与分级」。 */
  partial: boolean;
}

export interface GrowthAction {
  actor: string;
  priority: string;
  text: string;
}

export interface GrowthCleaning {
  rawRecords: number;
  keptRecords: number;
  droppedRecords: number;
  byMetric: Record<string, number>;
  convertedRecords: number;
  issueCount: number;
}

export interface GrowthNarrative {
  headline: string;
  summary: string;
  familyTips: string[];
  nurseNote: string;
  watchPoints: string[];
  source: 'llm' | 'template' | string;
  model?: string;
  usage?: Record<string, unknown>;
  cached?: boolean;
  reason?: string;
}

export interface GrowthUnifiedRisk {
  level: GrowthAlertLevel;
  levelLabel: string;
  color: string;
  sources: {
    growth: GrowthAlertLevel | null;
    carePlan: GrowthAlertLevel | null;
  };
  diverged: boolean;
  reason: string | null;
  carePlanSupportsYellow?: boolean;
  growthReasons?: Array<{ title?: string; level?: string }>;
  carePlanSignals?: Array<{ title?: string; level?: string }>;
}

export type FeedingType = 'breast' | 'formula' | 'mixed';

export interface FeedingLogInput {
  recordDate: string;
  feedType?: FeedingType;
  totalVolumeMl?: number;
  feedCount?: number;
  refusal?: boolean;
  choking?: boolean;
  vomitingCount?: number;
  poorFeeding?: boolean;
  note?: string;
}

export interface FeedingLog {
  id: number;
  babyId: number;
  recordDate: string;
  feedType: FeedingType | null;
  totalVolumeMl: number | null;
  feedCount: number | null;
  breastDurationMin: number | null;
  refusal: boolean;
  choking: boolean;
  vomitingCount: number;
  poorFeeding: boolean;
  note: string | null;
  createdAt: string | null;
}

export interface DevelopmentAssessmentInput {
  assessedAt?: string;
  correctedAgeMonths?: number;
  motorDelay?: boolean;
  fineMotorDelay?: boolean;
  languageDelay?: boolean;
  socialDelay?: boolean;
  abnormalSigns?: boolean;
  assessedBy?: string;
  note?: string;
}

export interface DevelopmentAssessment {
  id: number;
  babyId: number;
  assessedAt: string | null;
  correctedAgeMonths: number | null;
  motorDelay: boolean;
  fineMotorDelay: boolean;
  languageDelay: boolean;
  socialDelay: boolean;
  abnormalSigns: boolean;
  assessedBy: string | null;
  note: string | null;
  createdAt: string | null;
}

export interface GrowthAssessment {
  profile: GrowthProfile;
  standard: GrowthStandardInfo;
  cleaning: GrowthCleaning;
  dataIssues?: Array<Record<string, unknown>>;
  metrics: Record<GrowthMetric, GrowthMetricBlock>;
  coverage: GrowthCoverage;
  alert: GrowthAlert;
  forecast: Record<GrowthMetric, GrowthForecast | null>;
  risk: GrowthRisk;
  unifiedRisk?: GrowthUnifiedRisk;
  context?: Record<string, unknown>;
  actions: GrowthAction[];
  charts?: Record<string, unknown>;
  narrative?: GrowthNarrative;
  generatedAt: string;
  rulesVersion: string;
}

/** GET /growth/alert 的轻量返回：只带等级与动作，供列表页和推送使用。 */
export interface GrowthAlertSummary {
  alert: GrowthAlert;
  risk: GrowthRisk;
  unifiedRisk?: GrowthUnifiedRisk;
  standard: GrowthStandardInfo;
  actions: GrowthAction[];
}
