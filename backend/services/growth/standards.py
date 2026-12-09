"""生长标准与 Z-score 计算。

本模块是「生长监测与智能预警」的数值底座，负责：

1. 在 WHO / Fenton 两套标准的 LMS 参数表之间插值
2. 由 LMS 反解 Z 分数（Box-Cox 变换），并对 WHO 标准套用 |Z|>3 的分段校正
3. Z 分数与百分位的双向换算

约定（与前端 domain/growthCurve 保持一致）：
    输入量值统一使用「临床常用单位」——体重 kg、身长/身高 cm、头围 cm；
    标准数据内部按各自原生单位存放（Fenton 体重为 g），由本模块负责折算。

坐标轴口径：
    WHO    —— 横轴 = 月龄（月）
    Fenton —— 横轴 = 胎龄 PMA（周）
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Literal, Sequence

from .lms_data import LMS_TABLE, STANDARD_VALUE_UNIT

# 允许用一份「人工校对过的」LMS 表覆盖内置数据。
#
# 起因：内置的 Fenton 参数与公认参考值不符（40 周男婴体重中位数写成 1677g，
# 应约 3500g）。医学数据不能由工程侧猜，所以在拿到儿科给的 Fenton 2013 原表之前，
# 系统自动降级为 WHO + 矫正月龄；拿到之后把表放进 lms_override.py，
# 这里会优先生效，自检通过即自动切回 Fenton，不需要改任何代码。
try:  # pragma: no cover - 覆盖文件按需存在
    from .lms_override import LMS_TABLE_OVERRIDE, OVERRIDE_META
except ImportError:  # pragma: no cover
    LMS_TABLE_OVERRIDE = {}
    OVERRIDE_META = {}

if LMS_TABLE_OVERRIDE:
    LMS_TABLE = {**LMS_TABLE, **LMS_TABLE_OVERRIDE}

Standard = Literal["who", "fenton"]
Metric = Literal["weight", "height", "head"]
Gender = Literal["male", "female"]

# 各指标的临床常用单位，用于入参归一
CANONICAL_UNIT = {"weight": "kg", "height": "cm", "head": "cm"}


class OutOfStandardRange(ValueError):
    """测量点落在标准覆盖范围之外，无法给出可信 Z 分数。"""

    def __init__(self, standard: str, metric: str, x: float, lo: float, hi: float):
        self.standard, self.metric, self.x, self.lo, self.hi = standard, metric, x, lo, hi
        super().__init__(
            f"{standard.upper()} 标准对 {metric} 的覆盖范围是 {lo:g}~{hi:g}，当前 {x:g} 超出范围"
        )


@dataclass(frozen=True)
class LMS:
    """某一横轴位置上的 LMS 三元组。"""

    x: float
    L: float
    M: float
    S: float
    extrapolated: bool = False


@dataclass(frozen=True)
class ZScore:
    """一次 Z 分数评估的完整结果。"""

    z: float
    percentile: float
    lms: LMS
    method: str  # who_lms / who_lms_extreme / fenton_lms

    @property
    def label(self) -> str:
        return z_label(self.z)


def _rows(standard: Standard, metric: Metric, gender: Gender):
    key = (standard, metric, gender)
    if key not in LMS_TABLE:
        raise KeyError(f"缺少生长标准数据: {key}")
    return LMS_TABLE[key]


def standard_range(standard: Standard, metric: Metric, gender: Gender) -> tuple[float, float]:
    rows = _rows(standard, metric, gender)
    return rows[0][0], rows[-1][0]


def _interpolate(rows: Sequence[tuple[float, float, float, float]], x: float) -> LMS:
    """线性插值 L、M、S；超出首尾节点时按端点取值并标记 extrapolated。"""
    if x <= rows[0][0]:
        _, L, M, S = rows[0]
        return LMS(x=rows[0][0], L=L, M=M, S=S, extrapolated=x < rows[0][0])
    if x >= rows[-1][0]:
        _, L, M, S = rows[-1]
        return LMS(x=rows[-1][0], L=L, M=M, S=S, extrapolated=x > rows[-1][0])

    for i in range(len(rows) - 1):
        x0, L0, M0, S0 = rows[i]
        x1, L1, M1, S1 = rows[i + 1]
        if x0 <= x <= x1:
            r = (x - x0) / (x1 - x0) if x1 != x0 else 0.0
            return LMS(x=x, L=L0 + (L1 - L0) * r, M=M0 + (M1 - M0) * r, S=S0 + (S1 - S0) * r)
    # 理论上不可达
    _, L, M, S = rows[-1]
    return LMS(x=rows[-1][0], L=L, M=M, S=S, extrapolated=True)


def lookup_lms(standard: Standard, metric: Metric, gender: Gender, x: float) -> LMS:
    return _interpolate(_rows(standard, metric, gender), x)


def _to_native_value(standard: Standard, metric: Metric, value: float) -> float:
    """把临床单位折算为标准的原生单位（目前只有 Fenton 体重是 g）。"""
    native = STANDARD_VALUE_UNIT[standard][metric]
    if native == "g" and CANONICAL_UNIT[metric] == "kg":
        return value * 1000.0
    return value


def _from_native_value(standard: Standard, metric: Metric, value: float) -> float:
    native = STANDARD_VALUE_UNIT[standard][metric]
    if native == "g" and CANONICAL_UNIT[metric] == "kg":
        return value / 1000.0
    return value


def _boxcox_z(value: float, lms: LMS) -> float:
    L, M, S = lms.L, lms.M, lms.S
    if value <= 0:
        raise ValueError("测量值必须为正数")
    if abs(L) < 1e-4:
        return math.log(value / M) / S
    return ((value / M) ** L - 1.0) / (L * S)


def _boxcox_value(z: float, lms: LMS) -> float:
    L, M, S = lms.L, lms.M, lms.S
    if abs(L) < 1e-4:
        return M * math.exp(S * z)
    base = 1.0 + L * S * z
    if base <= 0:
        raise ValueError(f"Z={z:g} 在该 LMS 参数下不可逆变换")
    return M * base ** (1.0 / L)


def z_to_percentile(z: float) -> float:
    """标准正态累积分布，误差函数精确计算（不用查表近似）。"""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))) * 100.0


def _erf_inv(y: float) -> float:
    """erf 的反函数。erf 严格单调，用二分法求根，稳定且无需查表。"""
    if y == 0:
        return 0.0
    if abs(y) >= 1:
        raise ValueError("erf 反函数定义域为 (-1, 1)")
    lo, hi = -10.0, 10.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if math.erf(mid) < y:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13:
            break
    return (lo + hi) / 2.0


def percentile_to_z(percentile: float) -> float:
    return math.sqrt(2.0) * _erf_inv(percentile / 100.0 * 2.0 - 1.0)


def value_at_z(standard: Standard, metric: Metric, gender: Gender, x: float, z: float) -> float:
    """给定横轴位置与目标 Z，反算对应的临床单位测量值（画百分位曲线时使用）。"""
    lms = lookup_lms(standard, metric, gender, x)
    return _from_native_value(standard, metric, _boxcox_value(z, lms))


def z_score(
    value: float,
    standard: Standard,
    metric: Metric,
    gender: Gender,
    x: float,
    *,
    allow_extrapolate: bool = False,
) -> ZScore:
    """计算 Z 分数。

    WHO 标准对 |Z|>3 使用 WHO Anthro 的分段线性校正：直接用 LMS 反解在尾部会
    高估离散度，官方软件把 3SD 之外的区间按「2SD 到 3SD 的间距」线性外推。
    Fenton 曲线本身即为 LMS 生成，不额外校正。
    """
    lo, hi = standard_range(standard, metric, gender)
    if not allow_extrapolate and not (lo <= x <= hi):
        raise OutOfStandardRange(standard, metric, x, lo, hi)

    lms = lookup_lms(standard, metric, gender, x)
    native = _to_native_value(standard, metric, value)
    z = _boxcox_z(native, lms)
    method = "fenton_lms" if standard == "fenton" else "who_lms"

    if standard == "who" and abs(z) > 3.0:
        sign = 1.0 if z > 0 else -1.0
        m2 = _from_native_value(standard, metric, _boxcox_value(sign * 2.0, lms))
        m3 = _from_native_value(standard, metric, _boxcox_value(sign * 3.0, lms))
        step = abs(m3 - m2)
        if step > 1e-9:
            # 3SD 之外按 2SD→3SD 的间距线性外推，避免尾部被 LMS 曲线放大
            z = sign * (3.0 + abs(value - m3) / step)
        method = "who_lms_extreme"

    return ZScore(z=z, percentile=z_to_percentile(z), lms=lms, method=method)


# ---------------------------------------------------------------------------
# Z 分数的中文分级（WS/T 423-2022《7岁以下儿童生长标准》与 WHO 2006 的通行切点）
# ---------------------------------------------------------------------------

def z_band(z: float) -> tuple[str, str]:
    """返回 (中文分级, 建议色阶)。色阶为 green/yellow/orange/red。"""
    if z < -3.0:
        return "重度偏低", "red"
    if z < -2.0:
        return "中度偏低", "orange"
    if z < -1.0:
        return "轻度偏低", "yellow"
    if z <= 2.0:
        return "正常", "green"
    if z <= 3.0:
        return "偏高", "yellow"
    return "显著偏高", "orange"


def z_label(z: float) -> str:
    return z_band(z)[0]


def series_z(
    points: Iterable[tuple[float, float]],
    standard: Standard,
    metric: Metric,
    gender: Gender,
    *,
    allow_extrapolate: bool = False,
) -> list[tuple[float, float]]:
    """批量把 (x, value) 序列转成 (x, z)，跳过越界点。"""
    out: list[tuple[float, float]] = []
    for x, v in points:
        try:
            out.append((x, z_score(v, standard, metric, gender, x, allow_extrapolate=allow_extrapolate).z))
        except (OutOfStandardRange, ValueError):
            continue
    return out
