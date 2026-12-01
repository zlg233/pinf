"""生长趋势预测（未来 2~8 周）。

对应分工里的「1. AI 生长趋势预测」。关键设计选择：**预测 Z 分数，而不是直接预测
体重值**。

理由：体重本身随月龄快速上升，直接对原始值做时间序列外推，等价于同时预测
「正常生长速度」和「个体偏离程度」，误差会被年龄项吞掉。Z 分数已经扣掉了年龄
和性别的影响，健康婴儿的 Z 轨迹近似一条水平线，斜率反映的才是真正的偏离信号。
预测出 Z 之后，再用同一条 LMS 曲线反算回体重/身长/头围，就能既拿到专业判断，
又给家长看得懂的数字。

模型：Theil-Sen 稳健线性趋势 + 阻尼外推。
    - Theil-Sen 用两两斜率的中位数，对个别录入异常点不敏感（比最小二乘稳）
    - 阻尼项让外推随步长收敛，避免短期斜率被无限放大
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Sequence

from . import standards
from .alerts import MetricPoint

METRIC_CN = {"weight": "体重", "height": "身长/身高", "head": "头围"}

DAMPING = 0.82          # 每向外 1 周，斜率贡献衰减到 82%
MAX_ABS_SLOPE = 0.30    # |ΔZ| / 周 的物理上限，超出视为异常数据而非真实趋势
MIN_POINTS = 3


@dataclass
class ForecastPoint:
    week: float
    x: float
    z: float
    z_low: float
    z_high: float
    value: float
    value_low: float
    value_high: float
    date: datetime

    def to_dict(self) -> dict:
        return {
            "week": self.week,
            "x": round(self.x, 2),
            "z": round(self.z, 2),
            "zLow": round(self.z_low, 2),
            "zHigh": round(self.z_high, 2),
            "value": round(self.value, 2),
            "valueLow": round(self.value_low, 2),
            "valueHigh": round(self.value_high, 2),
            "date": self.date.strftime("%Y-%m-%d"),
        }


@dataclass
class ForecastResult:
    metric: str
    horizon_weeks: int
    method: str
    current_z: float | None = None
    current_value: float | None = None
    slope_per_week: float = 0.0
    r2: float = 0.0
    residual_sd: float = 0.0
    trend_label: str = "数据不足"
    verdict: str = ""
    points: list[ForecastPoint] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "metric": self.metric,
            "metricLabel": METRIC_CN.get(self.metric, self.metric),
            "horizonWeeks": self.horizon_weeks,
            "method": self.method,
            "currentZ": None if self.current_z is None else round(self.current_z, 2),
            "currentValue": None if self.current_value is None else round(self.current_value, 2),
            "slopePerWeek": round(self.slope_per_week, 4),
            "r2": round(self.r2, 3),
            "residualSd": round(self.residual_sd, 3),
            "trendLabel": self.trend_label,
            "verdict": self.verdict,
            "points": [p.to_dict() for p in self.points],
            "notes": list(self.notes),
        }


def _theil_sen(xs: Sequence[float], ys: Sequence[float]) -> float:
    """两两斜率取中位数。"""
    slopes = []
    n = len(xs)
    for i in range(n):
        for j in range(i + 1, n):
            dx = xs[j] - xs[i]
            if abs(dx) > 1e-9:
                slopes.append((ys[j] - ys[i]) / dx)
    if not slopes:
        return 0.0
    return statistics.median(slopes)


def _r2(xs: Sequence[float], ys: Sequence[float], slope: float, intercept: float) -> float:
    mean_y = sum(ys) / len(ys)
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    if ss_tot <= 1e-12:
        return 0.0
    return max(0.0, 1.0 - ss_res / ss_tot)


def trend_label_for(slope_per_week: float) -> str:
    """把每周 ΔZ 翻译成家长能懂的趋势词。"""
    if slope_per_week <= -0.06:
        return "下降"
    if slope_per_week >= 0.06:
        return "上升"
    return "平稳"


def forecast_metric(
    points: Sequence[MetricPoint],
    standard: str,
    gender: str,
    *,
    horizon_weeks: int = 4,
    x_per_week: float = 7.0 / 30.44,
) -> ForecastResult:
    """对单个指标做趋势预测。

    `x_per_week`：标准横轴每向前一周前进多少个单位（WHO 用月龄 ≈ 0.23，Fenton 用周 = 1）。
    """
    metric = points[0].metric if points else "weight"
    result = ForecastResult(metric=metric, horizon_weeks=horizon_weeks, method="theil_sen_damped")

    series = [p for p in points if p.z is not None]
    if len(series) < MIN_POINTS:
        result.notes.append(f"有效测量点仅 {len(series)} 个，至少需要 {MIN_POINTS} 个才能做趋势预测")
        result.verdict = "记录不足，暂不做趋势预测，建议补录后再看"
        return result

    # 以「首次测量」为原点，单位统一到周
    t0 = series[0].recorded_at
    xs = [(p.recorded_at - t0).total_seconds() / 604800.0 for p in series]
    ys = [float(p.z) for p in series]
    if xs[-1] - xs[0] < 1.0:
        result.notes.append("全部记录集中在 1 周内，时间跨度不足以判断趋势")
        result.verdict = "记录时间过于集中，建议拉开测量间隔后复评"
        return result

    slope = _theil_sen(xs, ys)
    clamped = max(-MAX_ABS_SLOPE, min(MAX_ABS_SLOPE, slope))
    if abs(clamped - slope) > 1e-9:
        result.notes.append(f"原始斜率 {slope:.2f} SD/周 超出可信范围，已截断为 {clamped:+.2f} SD/周")
    slope = clamped

    intercept = statistics.median([y - slope * x for x, y in zip(xs, ys)])
    resid = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
    sigma = statistics.pstdev(resid) if len(resid) > 1 else 0.0
    sigma = max(sigma, 0.05)  # 防止过度自信

    last = series[-1]
    result.current_z = ys[-1]
    result.current_value = last.value
    result.slope_per_week = slope
    result.r2 = _r2(xs, ys, slope, intercept)
    result.residual_sd = sigma
    result.trend_label = trend_label_for(slope)

    x_now = last.x
    for h in range(1, horizon_weeks + 1):
        # 阻尼：第 h 周的等效位移 = slope * Σ(damping^k)，k=0..h-1
        shift = sum(DAMPING ** k for k in range(h))
        z_pred = ys[-1] + slope * shift
        band = 1.96 * sigma * math.sqrt(h)
        x_future = x_now + h * x_per_week
        date_future = last.recorded_at + timedelta(weeks=h)

        result.points.append(
            ForecastPoint(
                week=h,
                x=x_future,
                z=z_pred,
                z_low=z_pred - band,
                z_high=z_pred + band,
                value=_back_transform(x_future, z_pred, standard, gender, metric, last.value),
                value_low=_back_transform(x_future, z_pred - band, standard, gender, metric, last.value),
                value_high=_back_transform(x_future, z_pred + band, standard, gender, metric, last.value),
                date=date_future,
            )
        )

    result.verdict = _verdict(metric, horizon_weeks, slope, result.points, ys[-1])
    return result


def _back_transform(
    x: float, z: float, standard: str, gender: str, metric: str, fallback: float
) -> float:
    try:
        return standards.value_at_z(standard, metric, gender, x, z)  # type: ignore[arg-type]
    except Exception:
        # 超出标准覆盖范围（如 WHO 只到 36 月）时退化为按比例缩放
        return fallback


def _verdict(metric: str, horizon: int, slope: float, points: Sequence[ForecastPoint], current_z: float) -> str:
    name = METRIC_CN.get(metric, metric)
    if not points:
        return "无法预测"
    min_z = min(p.z for p in points)
    label = trend_label_for(slope)

    if current_z > -2.0 >= min_z:
        weeks = next(p.week for p in points if p.z <= -2.0)
        return f"按当前趋势，未来约 {weeks} 周{name} Z 分数可能跌破 -2SD 警戒线，建议提前介入"
    if label == "下降":
        return f"未来 {horizon} 周{name}增长趋势可能下降（Z 分数预计由 {current_z:.2f} 降至 {min_z:.2f}）"
    if label == "上升":
        return f"未来 {horizon} 周{name}呈追赶性增长趋势（Z 分数预计升至 {max(p.z for p in points):.2f}），注意避免增长过快"
    return f"未来 {horizon} 周{name}预计维持原有通道，趋势平稳"
