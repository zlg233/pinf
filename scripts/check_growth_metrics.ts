/**
 * 生长曲线领域层自测（不依赖构建工具，直接 node 跑）。
 *
 *   node --experimental-strip-types scripts/check_growth_metrics.ts
 *
 * 重点核对三件事：
 *   1. Z 分数在中位数处为 0、百分位换算可逆
 *   2. SD 参考线的取值与后端 Python 实现一致（同一 LMS 参数应得到同一个数）
 *   3. 等级汇总取最严重者，色卡颜色与后端一致
 */

import {
  buildReferenceLines,
  measure,
  summarizeAlerts,
  valueAtZ,
  zBand,
  zScore,
  zToPercentile,
} from '../wx_end/src/domain/growthCurve/growthMetrics.ts';

let failed = 0;

function check(name: string, cond: boolean, detail = ''): void {
  if (cond) {
    console.log(`  PASS  ${name}`);
  } else {
    failed += 1;
    console.log(`  FAIL  ${name}${detail ? '  ' + detail : ''}`);
  }
}

function near(a: number, b: number, tol = 1e-3): boolean {
  return Math.abs(a - b) <= tol;
}

// WHO 男孩 6 月龄体重 LMS（与前端 whoData.ts 一致）
const weight6m = [
  { ageMonths: 5, L: 0.219866801, M: 7.041836432, S: 0.121040119 },
  { ageMonths: 6, L: 0.077505598, M: 7.630425182, S: 0.1182712 },
  { ageMonths: 7, L: -0.02190761, M: 8.162951035, S: 0.116153695 },
];

console.log('=== 1. Z 分数 ===');
const mid = measure(weight6m, 6, 7.630425182);
check('测到中位数时 Z = 0', mid.z !== null && near(mid.z, 0, 1e-6), `实际 ${mid.z}`);
check('中位数对应第 50 百分位', mid.percentile !== null && near(mid.percentile, 50, 0.5), `实际 ${mid.percentile}`);
check('正常区间判为 green', mid.band?.level === 'green');

const heavy = measure(weight6m, 6, 10.0);
check('10kg / 6 月男婴应为偏高', heavy.z !== null && heavy.z > 2, `实际 Z=${heavy.z}`);

const light = measure(weight6m, 6, 5.0);
check('5kg / 6 月男婴应为重度偏低', light.band?.level === 'red', `实际 ${light.band?.label}`);

console.log('\n=== 2. 参考线与后端对拍 ===');
// 后端 Python：value_at_z("who","weight","male",6,-2) ≈ 6.329，z=0 ≈ 7.630
const atSix = { ageMonths: 6, L: 0.077505598, M: 7.630425182, S: 0.1182712 };
check('z=0 → 7.630', near(valueAtZ(atSix, 0) ?? 0, 7.630, 0.005), `实际 ${valueAtZ(atSix, 0)}`);
const p2 = valueAtZ(atSix, -2) ?? 0;
const back = zScore(p2, atSix) ?? NaN;
check('z=-2 往返误差 < 1e-6', near(back, -2, 1e-6), `实际 ${back}`);

const lines = buildReferenceLines(weight6m, 5, 7, [-2, 0, 2], 4);
check('生成 3 条参考线', lines.length === 3);
check('每条 5 个点', lines.every((l) => l.points.length === 5));
// 5~7 月龄分 4 步插值，第 3 个点正好落在 6 月龄，应等于该月龄中位数 7.630
check('z=0 线在 6 月龄处等于中位数 7.630',
  near(lines.find((l) => l.z === 0)!.points[2].value ?? 0, 7.63, 0.005),
  `实际 ${lines.find((l) => l.z === 0)!.points[2].value}`);

console.log('\n=== 3. 百分位换算 ===');
check('z=-2 → 约 2.28%', near(zToPercentile(-2), 2.275, 0.01), `实际 ${zToPercentile(-2)}`);
check('z=0 → 50%', near(zToPercentile(0), 50, 1e-6));
check('z=1.881 → 约 97%', near(zToPercentile(1.881), 97, 0.05), `实际 ${zToPercentile(1.881)}`);

console.log('\n=== 4. 分级切点 ===');
check('z=-3.5 红', zBand(-3.5).level === 'red');
check('z=-2.5 橙', zBand(-2.5).level === 'orange');
check('z=-1.5 黄', zBand(-1.5).level === 'yellow');
check('z=0 绿', zBand(0).level === 'green');
check('z=2.5 黄', zBand(2.5).level === 'yellow');
check('z=3.5 橙', zBand(3.5).level === 'orange');

console.log('\n=== 5. 多指标汇总 ===');
const s1 = summarizeAlerts([
  { metric: 'weight', z: 0.1 },
  { metric: 'height', z: -1.4 },
  { metric: 'head', z: -2.5 },
]);
check('取最严重者（橙）', s1.level === 'orange', `实际 ${s1.level}`);
check('只记录非正常项', s1.reasons.length === 2, `实际 ${s1.reasons.length}`);
check('色卡与后端一致', s1.color === '#E8823A', s1.color);

const s2 = summarizeAlerts([{ metric: 'weight', z: 0.2 }], { minMetricsForVerdict: 3 });
check('记录不足时标记 insufficient', s2.insufficient === true);

const s3 = summarizeAlerts([
  { metric: 'weight', z: null },
  { metric: 'height', z: null },
]);
check('全空时不算正常（insufficient）', s3.insufficient === true);
check('全空时等级仍为 green 占位', s3.level === 'green');

console.log(`\n${failed === 0 ? '全部通过' : `${failed} 项失败`}`);
process.exit(failed === 0 ? 0 : 1);
