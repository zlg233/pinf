"""预警规则参数。

所有阈值集中在这里，方便儿科/护理团队按自家诊疗路径调整，不必改代码逻辑。
后续接配置中心时，只需把 `AlertRules.from_dict()` 的数据源从常量换成下发的 JSON。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Literal


@dataclass(frozen=True)
class ZThresholds:
    """Z 分数分级切点（WS/T 423-2022 与 WHO 2006 通行切点）。"""

    severe_low: float = -3.0    # 重度低下
    moderate_low: float = -2.0  # 中度低下
    mild_low: float = -1.0      # 轻度偏低
    mild_high: float = 2.0      # 偏高
    high: float = 3.0           # 显著偏高


@dataclass(frozen=True)
class AlertRules:
    z: ZThresholds = field(default_factory=ZThresholds)

    # —— 跨百分位带下降（1 SD ≈ 一条主要百分位带）——
    crossing_orange: float = -0.67   # 相邻两次 Z 下降 ≥ 0.67 → 橙
    crossing_red: float = -1.34      # 下降 ≥ 1.34 → 红
    sustained_decline: float = -0.67  # 连续 3 点累计下降 ≥ 0.67 → 橙

    # —— 生长速度（相对同龄期望值的比例）——
    velocity_warn_ratio: float = 0.60  # 不足期望 60% → 橙
    velocity_red_ratio: float = 0.30   # 不足期望 30% → 红
    velocity_min_span_days: float = 14.0  # 两次测量间隔过短时不做速度判断

    # —— 纵向失衡（体重 Z 与身长 Z 之差，近似 weight-for-length）——
    wasting_orange: float = -1.0
    wasting_red: float = -2.0

    # —— 头围专项 ——
    head_low_orange: float = -2.0
    head_high_orange: float = 3.0

    # —— 趋势预测触发的预警 ——
    forecast_break_z: float = -2.0
    forecast_decline: float = -0.67

    # —— 数据充分性 ——
    min_points_for_trend: int = 3
    stale_record_days: float = 30.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "AlertRules":
        if not isinstance(data, dict) or not data:
            return cls()
        base = cls()
        z_data = data.get("z") if isinstance(data.get("z"), dict) else {}
        parsed_z = {}
        for k, v in z_data.items():
            if hasattr(base.z, k):
                try:
                    parsed_z[k] = float(v)
                except (TypeError, ValueError):
                    continue
        z = replace(base.z, **parsed_z)
        flat = {}
        for k, v in data.items():
            if k == "z" or not hasattr(base, k):
                continue
            default_val = getattr(base, k)
            try:
                flat[k] = int(v) if isinstance(default_val, int) else float(v)
            except (TypeError, ValueError):
                continue
        return replace(base, z=z, **flat)


# ---------------------------------------------------------------------------
# 同龄期望增速
#   体重：克/天；身长、头围：厘米/月
#   区间按「矫正月龄」分档，取该档的常规增速下限作为期望值
# ---------------------------------------------------------------------------

WEIGHT_GAIN_G_PER_DAY: tuple[tuple[float, float], ...] = (
    (3.0, 25.0),
    (6.0, 15.0),
    (9.0, 11.0),
    (12.0, 9.0),
    (24.0, 5.5),
    (36.0, 3.5),
)

LENGTH_GAIN_CM_PER_MONTH: tuple[tuple[float, float], ...] = (
    (3.0, 3.5),
    (6.0, 2.0),
    (12.0, 1.2),
    (24.0, 0.9),
    (36.0, 0.7),
)

HEAD_GAIN_CM_PER_MONTH: tuple[tuple[float, float], ...] = (
    (3.0, 2.0),
    (6.0, 1.0),
    (12.0, 0.5),
    (24.0, 0.3),
    (36.0, 0.2),
)

EXPECTED_GAIN: dict[str, tuple[tuple[float, float], ...]] = {
    "weight": WEIGHT_GAIN_G_PER_DAY,
    "height": LENGTH_GAIN_CM_PER_MONTH,
    "head": HEAD_GAIN_CM_PER_MONTH,
}

GAIN_UNIT = {"weight": "g/天", "height": "cm/月", "head": "cm/月"}


def expected_gain(metric: str, age_months: float) -> float:
    """返回该月龄下的期望增速（体重 g/天，身长头围 cm/月）。"""
    table = EXPECTED_GAIN.get(metric)
    if not table:
        return 0.0
    for upper, value in table:
        if age_months <= upper:
            return value
    return table[-1][1]


Level = Literal["green", "yellow", "orange", "red"]

LEVEL_ORDER: dict[str, int] = {"green": 0, "yellow": 1, "orange": 2, "red": 3}
LEVEL_LABEL: dict[str, str] = {
    "green": "正常",
    "yellow": "黄色预警",
    "orange": "橙色预警",
    "red": "红色预警",
}
LEVEL_COLOR: dict[str, str] = {
    "green": "#2E9E5B",
    "yellow": "#E8B23A",
    "orange": "#E8823A",
    "red": "#D94A4A",
}
