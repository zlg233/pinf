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

export type GrowthAlertLevel = 'green' | 'yellow' | 'orange' | 'red';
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
  axis: 'corrected' | 'actual';
  axisUnit: string;
  axisLabel: string;
  note: string;
  fallback?: { from: string; reason?: string } | null;
  health?: Record<string, { usable: boolean; issueCount: number }>;
}

export interface GrowthSeriesPoint {
  x: number;
  value: number;
  z: number | null;
  date: string;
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

export interface GrowthAssessment {
  profile: GrowthProfile;
  standard: GrowthStandardInfo;
  cleaning: GrowthCleaning;
  dataIssues?: Record<string, unknown>[];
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

export interface GrowthAlertSummary {
  alert: GrowthAlert;
  risk: GrowthRisk;
  unifiedRisk?: GrowthUnifiedRisk;
  standard: GrowthStandardInfo;
  actions: GrowthAction[];
}
