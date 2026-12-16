/**
 * 生长曲线的 Z 分数、SD 参考线与预警色卡（前端领域层）。
 *
 * 与后端 `backend/services/growth/standards.py` 同一套算法，用于：
 *   1. 在生长曲线上画 ±1/±2/±3 SD 参考线
 *   2. 把最新一次测量换算成 Z 分数并给出预警色卡
 *   3. 汇总多指标等级，供护理端色卡与家庭端提示条使用
 *
 * 设计原则：本文件**不 import 任何模块**。LMS 数据由调用方传入（从
 * `@/utils/whoData` / `@/utils/fentonData` 取），这样既能避免循环依赖，
 * 也能直接用 node 跑自测。服务端才是分级的权威来源，这里的判断只用于
 * 首屏即时渲染，最终结论以 `/growth/assessment` 返回为准。
 */

export interface LMSPoint {
  ageMonths: number;
  L: number;
  M: number;
  S: number;
}

export type AlertLevel = 'green' | 'yellow' | 'orange' | 'red';

export interface ZBand {
  label: string;
  level: AlertLevel;
  color: string;
}

export const LEVEL_COLOR: Record<AlertLevel, string> = {
  green: '#2E9E5B',
  yellow: '#E8B23A',
  orange: '#E8823A',
  red: '#D94A4A'  // 与后端 services/growth/rules.py LEVEL_COLOR 保持一致,
};

export const LEVEL_LABEL: Record<AlertLevel, string> = {
  green: '正常',
  yellow: '黄色预警',
  orange: '橙色预警',
  red: '红色预警',
};

const EPS = 1e-4;

/** 在 LMS 表上线性插值；超出首尾时按端点取值（不外推）。 */
export function interpolateLMS(points: LMSPoint[], x: number): LMSPoint | null {
  if (!points || points.length === 0) return null;
  const sorted = [...points].sort((a, b) => a.ageMonths - b.ageMonths);
  if (x <= sorted[0].ageMonths) return sorted[0];
  if (x >= sorted[sorted.length - 1].ageMonths) return sorted[sorted.length - 1];

  for (let i = 0; i < sorted.length - 1; i++) {
    const left = sorted[i];
    const right = sorted[i + 1];
    if (x >= left.ageMonths && x <= right.ageMonths) {
      const r = right.ageMonths === left.ageMonths ? 0 : (x - left.ageMonths) / (right.ageMonths - left.ageMonths);
      return {
        ageMonths: x,
        L: left.L + (right.L - left.L) * r,
        M: left.M + (right.M - left.M) * r,
        S: left.S + (right.S - left.S) * r,
      };
    }
  }
  return sorted[sorted.length - 1];
}

/** 由测量值反解 Z 分数（Box-Cox 变换）。 */
export function zScore(value: number, lms: LMSPoint): number | null {
  if (!lms || !Number.isFinite(value) || value <= 0 || lms.M <= 0 || lms.S <= 0) return null;
  if (Math.abs(lms.L) < EPS) {
    return Math.log(value / lms.M) / lms.S;
  }
  return (Math.pow(value / lms.M, lms.L) - 1) / (lms.L * lms.S);
}

/** 由 Z 分数反算测量值，用于绘制百分位参考线。 */
export function valueAtZ(lms: LMSPoint, z: number): number | null {
  if (!lms) return null;
  if (Math.abs(lms.L) < EPS) {
    return lms.M * Math.exp(lms.S * z);
  }
  const base = 1 + lms.L * lms.S * z;
  if (base <= 0) return null;
  return lms.M * Math.pow(base, 1 / lms.L);
}

/** 标准正态累积分布，Z → 百分位。 */
export function zToPercentile(z: number): number {
  // Abramowitz-Stegun 7.1.26 误差函数近似，精度 ~1e-7，足够展示
  const sign = z < 0 ? -1 : 1;
  const abs = Math.abs(z) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * abs);
  const y =
    1 -
    ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) *
      t *
      Math.exp(-abs * abs);
  return sign === 1 ? ((1 + y) / 2) * 100 : ((1 - y) / 2) * 100;
}

/** Z 分数 → 中文分级 + 色卡。切点与后端 z_band 一致。 */
export function zBand(z: number): ZBand {
  if (z < -3) return { label: '重度偏低', level: 'red', color: LEVEL_COLOR.red };
  if (z < -2) return { label: '中度偏低', level: 'orange', color: LEVEL_COLOR.orange };
  if (z < -1) return { label: '轻度偏低', level: 'yellow', color: LEVEL_COLOR.yellow };
  if (z <= 2) return { label: '正常', level: 'green', color: LEVEL_COLOR.green };
  if (z <= 3) return { label: '偏高', level: 'yellow', color: LEVEL_COLOR.yellow };
  return { label: '显著偏高', level: 'orange', color: LEVEL_COLOR.orange };
}

/**
 * 生成曲线上的 SD 参考线数据，直接喂给图表。
 * 返回 [{ z, points: [{ x, value }] }]，未覆盖到的点 value 为 null。
 */
export function buildReferenceLines(
  lmsPoints: LMSPoint[],
  xMin: number,
  xMax: number,
  zLines: number[] = [-3, -2, -1, 0, 1, 2, 3],
  steps = 24,
): Array<{ z: number; points: Array<{ x: number; value: number | null }> }> {
  if (xMax <= xMin || !lmsPoints?.length) return [];
  const step = (xMax - xMin) / Math.max(1, steps);
  return zLines.map((z) => ({
    z,
    points: Array.from({ length: steps + 1 }, (_, i) => {
      const x = xMin + step * i;
      const lms = interpolateLMS(lmsPoints, x);
      return { x: Number(x.toFixed(2)), value: lms ? Number((valueAtZ(lms, z) ?? 0).toFixed(3)) : null };
    }),
  }));
}

/** 一次测量的完整换算结果，供 UI 直接渲染。 */
export interface MeasurementZ {
  x: number;
  value: number;
  z: number | null;
  percentile: number | null;
  band: ZBand | null;
}

export function measure(metricPoints: LMSPoint[], x: number, value: number): MeasurementZ {
  const lms = interpolateLMS(metricPoints, x);
  const z = lms ? zScore(value, lms) : null;
  return {
    x,
    value,
    z,
    percentile: z === null ? null : Number(zToPercentile(z).toFixed(1)),
    band: z === null ? null : zBand(z),
  };
}

// ---------------------------------------------------------------------------
// 预警等级汇总与色卡
// ---------------------------------------------------------------------------

export interface MetricSnapshot {
  metric: 'weight' | 'height' | 'head';
  z: number | null;
}

export interface AlertSummary {
  level: AlertLevel;
  label: string;
  color: string;
  reasons: Array<{ metric: string; title: string; level: AlertLevel }>;
  /** 数据太少时前端应显示“记录不足”而不是绿色 */
  insufficient: boolean;
}

const METRIC_CN: Record<string, string> = { weight: '体重', height: '身长/身高', head: '头围' };
const ORDER: Record<AlertLevel, number> = { green: 0, yellow: 1, orange: 2, red: 3 };

export function worstLevel(levels: AlertLevel[]): AlertLevel {
  return levels.reduce<AlertLevel>((acc, cur) => (ORDER[cur] > ORDER[acc] ? cur : acc), 'green');
}

export function levelColor(level: AlertLevel): string {
  return LEVEL_COLOR[level];
}

export function levelLabel(level: AlertLevel): string {
  return LEVEL_LABEL[level];
}

/**
 * 汇总多个指标的 Z 分数 → 一个对外等级。
 * 只覆盖单点规则（Z 落点）；生长速度、跨线下降等纵向规则必须由后端算，
 * 前端不做重复实现，避免两边判出不同结果。
 */
export function summarizeAlerts(
  snapshots: MetricSnapshot[],
  options: { minMetricsForVerdict?: number } = {},
): AlertSummary {
  const minMetrics = options.minMetricsForVerdict ?? 1;
  const valid = snapshots.filter((s) => s.z !== null && Number.isFinite(s.z));
  const reasons: AlertSummary['reasons'] = [];

  for (const item of valid) {
    const band: ZBand = zBand(item.z as number);
    if (band.level === 'green') continue;
    reasons.push({
      metric: item.metric,
      title: `${METRIC_CN[item.metric] ?? item.metric}${band.label}`,
      level: band.level,
    });
  }

  const level = worstLevel(reasons.map((r) => r.level));
  return {
    level,
    label: LEVEL_LABEL[level],
    color: LEVEL_COLOR[level],
    reasons,
    insufficient: valid.length < minMetrics,
  };
}

/**
 * 曲线点的着色：正常绿、轻度黄、中度橙、重度红；
 * 被判定为测量误差的点返回空心样式，避免家长把一次量错当成真实恶化。
 */
export function pointStyle(z: number | null, usable = true): { color: string; fill: string; hollow: boolean } {
  if (z === null) {
    return { color: '#B9BEC4', fill: '#FFFFFF', hollow: true };
  }
  const band = zBand(z);
  return { color: band.color, fill: usable ? band.color : '#FFFFFF', hollow: !usable };
}
