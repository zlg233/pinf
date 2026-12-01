"""黄 / 橙 / 红 三级预警规则引擎。

对应分工里的「③ 按既定医学规则实现黄/橙/红三级预警」。设计原则：

1. **规则可追溯**：每一条预警都带 `code + 证据数值`，护理端能看懂「为什么报」，
   不复存在只给一个颜色、说不清依据的黑箱。
2. **阈值可配置**：全部切点在 `rules.py`，由儿科与护理团队确认后即可下发。
3. **单指标 → 多指标 → 纵向** 三层递进：
   - 单点：该时间点的 Z 分数落在哪一档
   - 多指标：体重与身长是否失衡（近似 weight-for-length，提示消瘦）
   - 纵向：生长速度是否达标、是否跨百分位带下滑、趋势预测是否要跌破警戒线
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Sequence

from .rules import (
    GAIN_UNIT,
    LEVEL_COLOR,
    LEVEL_LABEL,
    LEVEL_ORDER,
    AlertRules,
    expected_gain,
)

METRIC_CN = {"weight": "体重", "height": "身长/身高", "head": "头围"}


@dataclass
class Reason:
    code: str
    level: str
    metric: str
    title: str
    detail: str
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "level": self.level,
            "levelLabel": LEVEL_LABEL[self.level],
            "metric": self.metric,
            "metricLabel": METRIC_CN.get(self.metric, self.metric),
            "title": self.title,
            "detail": self.detail,
            "evidence": self.evidence,
        }


@dataclass
class MetricPoint:
    """一个测量点在标准坐标系中的位置。"""

    metric: str
    x: float              # 标准横轴（WHO 月龄 / Fenton 周）
    value: float          # 临床单位：kg / cm
    recorded_at: datetime
    age_months: float     # 矫正月龄，用于选同龄期望增速
    z: float | None = None
    percentile: float | None = None
    flags: list[str] = field(default_factory=list)
    # 是否参与分级判定：疑似测量误差的点只画图、不判级，否则一次量错就能把孩子判成红色
    usable: bool = True


@dataclass
class AlertResult:
    level: str
    reasons: list[Reason]
    confidence: str
    data_notes: list[str] = field(default_factory=list)

    @property
    def level_label(self) -> str:
        return LEVEL_LABEL[self.level]

    @property
    def color(self) -> str:
        return LEVEL_COLOR[self.level]

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "levelLabel": self.level_label,
            "color": self.color,
            "confidence": self.confidence,
            "reasons": [r.to_dict() for r in self.reasons],
            "dataNotes": list(self.data_notes),
            "triggeredCodes": [r.code for r in self.reasons],
        }


def _worst(levels: Iterable[str]) -> str:
    worst = "green"
    for lv in levels:
        if LEVEL_ORDER.get(lv, 0) > LEVEL_ORDER.get(worst, 0):
            worst = lv
    return worst


# ---------------------------------------------------------------------------
# 规则 1：单点 Z 分级
# ---------------------------------------------------------------------------

def _z_reasons(point: MetricPoint, rules: AlertRules) -> list[Reason]:
    if point.z is None:
        return []
    z = point.z
    th = rules.z
    name = METRIC_CN.get(point.metric, point.metric)
    ev = {"z": round(z, 2), "percentile": round(point.percentile or 0, 1), "value": round(point.value, 2)}

    if z < th.severe_low:
        return [Reason("Z_SEVERE_LOW", "red", point.metric, f"{name}重度低下",
                       f"{name} Z={z:.2f}，低于 -3SD（约第 0.1 百分位），已达重度营养不良/生长障碍区间", ev)]
    if z < th.moderate_low:
        return [Reason("Z_MODERATE_LOW", "orange", point.metric, f"{name}中度低下",
                       f"{name} Z={z:.2f}，位于 -2SD ~ -3SD（约第 0.1~2.3 百分位），需儿科评估", ev)]
    if z < th.mild_low:
        return [Reason("Z_MILD_LOW", "yellow", point.metric, f"{name}轻度偏低",
                       f"{name} Z={z:.2f}，位于 -1SD ~ -2SD（约第 2.3~15.9 百分位），纳入家庭监测", ev)]
    if z > th.high:
        return [Reason("Z_HIGH", "orange", point.metric, f"{name}显著偏高",
                       f"{name} Z={z:.2f}，高于 +3SD，需排查内分泌/遗传代谢因素与喂养过度", ev)]
    if z > th.mild_high:
        return [Reason("Z_MILD_HIGH", "yellow", point.metric, f"{name}偏高",
                       f"{name} Z={z:.2f}，高于 +2SD（约第 97.7 百分位），注意喂养量与体重增速", ev)]
    return []


# ---------------------------------------------------------------------------
# 规则 2：生长速度
# ---------------------------------------------------------------------------

def _velocity_reason(points: Sequence[MetricPoint], rules: AlertRules) -> Reason | None:
    if len(points) < 2:
        return None
    prev, cur = points[-2], points[-1]
    span_days = (cur.recorded_at - prev.recorded_at).total_seconds() / 86400.0
    if span_days < rules.velocity_min_span_days:
        return None

    metric = cur.metric
    name = METRIC_CN.get(metric, metric)
    age = max(0.0, (cur.age_months + prev.age_months) / 2.0)
    exp = expected_gain(metric, age)
    if exp <= 0:
        return None

    if metric == "weight":
        actual = (cur.value - prev.value) * 1000.0 / span_days  # g/天
    else:
        actual = (cur.value - prev.value) / (span_days / 30.44)  # cm/月

    ratio = actual / exp
    ev = {
        "actual": round(actual, 2),
        "expected": round(exp, 2),
        "ratio": round(ratio, 2),
        "unit": GAIN_UNIT[metric],
        "spanDays": round(span_days, 1),
        "from": prev.recorded_at.isoformat(),
        "to": cur.recorded_at.isoformat(),
    }

    if ratio < rules.velocity_red_ratio:
        return Reason("VELOCITY_SEVERE", "red", metric, f"{name}增速严重不足",
                      f"最近 {span_days:.0f} 天{name}增速 {actual:.2f}{GAIN_UNIT[metric]}，"
                      f"不足同龄期望（{exp:.2f}）的 30%，提示生长停滞", ev)
    if ratio < rules.velocity_warn_ratio:
        return Reason("VELOCITY_DEFICIT", "orange", metric, f"{name}增速不足",
                      f"最近 {span_days:.0f} 天{name}增速 {actual:.2f}{GAIN_UNIT[metric]}，"
                      f"仅为同龄期望（{exp:.2f}）的 {ratio * 100:.0f}%，需加强喂养评估", ev)
    return None


# ---------------------------------------------------------------------------
# 规则 3：跨百分位带下降
# ---------------------------------------------------------------------------

def _crossing_reasons(points: Sequence[MetricPoint], rules: AlertRules) -> list[Reason]:
    zs = [(p, p.z) for p in points if p.z is not None]
    if len(zs) < 2:
        return []
    reasons: list[Reason] = []
    metric = points[-1].metric
    name = METRIC_CN.get(metric, metric)

    worst_dz = 0.0
    worst_pair: tuple[MetricPoint, MetricPoint] | None = None
    for (p0, z0), (p1, z1) in zip(zs, zs[1:]):
        dz = z1 - z0
        if dz < worst_dz:
            worst_dz, worst_pair = dz, (p0, p1)

    if worst_pair and worst_dz <= rules.crossing_red:
        p0, p1 = worst_pair
        reasons.append(Reason(
            "CENTILE_CROSSING_SEVERE", "red", metric, f"{name}大幅跨线下降",
            f"{p0.recorded_at:%Y-%m-%d} 至 {p1.recorded_at:%Y-%m-%d} 的 Z 分数由 {p0.z:.2f} 降至 {p1.z:.2f}"
            f"（ΔZ={worst_dz:.2f}，超过 1.34 SD），已跨越两条以上主要百分位带",
            {"deltaZ": round(worst_dz, 2), "from": p0.recorded_at.isoformat(), "to": p1.recorded_at.isoformat()},
        ))
    elif worst_pair and worst_dz <= rules.crossing_orange:
        p0, p1 = worst_pair
        reasons.append(Reason(
            "CENTILE_CROSSING", "orange", metric, f"{name}跨百分位带下降",
            f"{p0.recorded_at:%Y-%m-%d} 至 {p1.recorded_at:%Y-%m-%d} 的 Z 分数由 {p0.z:.2f} 降至 {p1.z:.2f}"
            f"（ΔZ={worst_dz:.2f}），提示生长轨迹偏离原有通道",
            {"deltaZ": round(worst_dz, 2), "from": p0.recorded_at.isoformat(), "to": p1.recorded_at.isoformat()},
        ))

    # 连续下滑：最近 3 点单调下降且累计超过阈值
    tail = zs[-3:]
    if len(tail) == 3 and tail[0][1] > tail[1][1] > tail[2][1]:
        total = tail[2][1] - tail[0][1]
        if total <= rules.sustained_decline:
            reasons.append(Reason(
                "SUSTAINED_DECLINE", "orange", metric, f"{name}连续下滑",
                f"最近 3 次测量 Z 分数持续下降，累计 {total:.2f} SD，"
                f"虽未单次跨线，但下降趋势明确，需排查摄入不足",
                {"deltaZ": round(total, 2)},
            ))
    return reasons


# ---------------------------------------------------------------------------
# 规则 4：单指标专项
# ---------------------------------------------------------------------------

def _special_reasons(points: Sequence[MetricPoint], rules: AlertRules) -> list[Reason]:
    if not points:
        return []
    last = points[-1]
    if last.z is None:
        return []
    out: list[Reason] = []
    if last.metric == "head":
        if last.z < rules.head_low_orange:
            out.append(Reason("HEAD_LOW", "orange", "head", "头围偏小需排查",
                              f"头围 Z={last.z:.2f}，低于 -2SD，需排查小头畸形、颅缝早闭及宫内感染史",
                              {"z": round(last.z, 2)}))
        elif last.z > rules.head_high_orange:
            out.append(Reason("HEAD_HIGH", "orange", "head", "头围偏大需排查",
                              f"头围 Z={last.z:.2f}，高于 +3SD，需排查脑积水与家族性大头",
                              {"z": round(last.z, 2)}))
    return out


# ---------------------------------------------------------------------------
# 规则 5：体重-身长失衡（近似 weight-for-length）
# ---------------------------------------------------------------------------

def _wasting_reason(
    weight_pts: Sequence[MetricPoint], height_pts: Sequence[MetricPoint], rules: AlertRules
) -> Reason | None:
    if not weight_pts or not height_pts:
        return None
    w, h = weight_pts[-1], height_pts[-1]
    if w.z is None or h.z is None:
        return None
    gap_days = abs((w.recorded_at - h.recorded_at).total_seconds()) / 86400.0
    if gap_days > 14:
        return None
    diff = w.z - h.z
    ev = {"weightZ": round(w.z, 2), "heightZ": round(h.z, 2), "diff": round(diff, 2), "gapDays": round(gap_days, 1)}
    if diff <= rules.wasting_red:
        return Reason("WASTING_SEVERE", "red", "weight", "重度消瘦（体重-身长失衡）",
                      f"体重 Z（{w.z:.2f}）比身长 Z（{h.z:.2f}）低 {abs(diff):.2f} SD，"
                      f"身长相对保留而体重明显落后，提示急性营养不足", ev)
    if diff <= rules.wasting_orange:
        return Reason("WASTING_SUSPECT", "orange", "weight", "疑似消瘦（体重-身长失衡）",
                      f"体重 Z（{w.z:.2f}）比身长 Z（{h.z:.2f}）低 {abs(diff):.2f} SD，"
                      f"需评估近期奶量与疾病消耗", ev)
    return None


# ---------------------------------------------------------------------------
# 规则 6：趋势预测注入
# ---------------------------------------------------------------------------

def forecast_reasons(metric: str, forecast: dict, rules: AlertRules) -> list[Reason]:
    """由 forecast 模块产出后回灌到预警，实现「还没发生但即将发生」的前置提示。"""
    points = forecast.get("points") or []
    if not points:
        return []
    name = METRIC_CN.get(metric, metric)
    current = forecast.get("currentZ")
    min_z = min((p["z"] for p in points if p.get("z") is not None), default=None)
    if min_z is None or current is None:
        return []

    out: list[Reason] = []
    decline = current - min_z   # 正值代表预测下行
    horizon = forecast.get("horizonWeeks", 4)

    if current > rules.forecast_break_z >= min_z:
        out.append(Reason("FORECAST_BREAK", "yellow", metric, f"{name}预测将跌破 -2SD",
                          f"按当前趋势外推 {horizon} 周，{name} Z 分数将由 {current:.2f} 降至 {min_z:.2f}，"
                          f"预计跌破 -2SD 警戒线",
                          {"currentZ": round(current, 2), "minZ": round(min_z, 2), "decline": round(decline, 2)}))
    elif decline >= abs(rules.forecast_decline):
        out.append(Reason("FORECAST_DECLINE", "yellow", metric, f"{name}预测持续下滑",
                          f"按当前趋势外推 {horizon} 周，{name} Z 分数预计下降 {decline:.2f} SD",
                          {"currentZ": round(current, 2), "minZ": round(min_z, 2), "decline": round(decline, 2)}))
    return out


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------

def evaluate(
    points_by_metric: dict[str, list[MetricPoint]],
    rules: AlertRules | None = None,
    forecasts: dict[str, dict] | None = None,
    now: datetime | None = None,
) -> AlertResult:
    rules = rules or AlertRules()
    now = now or datetime.utcnow()
    reasons: list[Reason] = []
    notes: list[str] = []

    # 只用可参与判级的点；被判为疑似测量误差的点（flags 里带病）不参与三级预警，
    # 但仍留在上游的曲线数据里，前端会把它画成空心点提示复核。
    judged: dict[str, list[MetricPoint]] = {}
    excluded = 0
    for metric, pts in points_by_metric.items():
        usable = [p for p in pts if p.usable]
        excluded += len(pts) - len(usable)
        judged[metric] = usable
    if excluded:
        notes.append(f"{excluded} 个疑似测量误差的点已排除在分级判定之外（仍保留在曲线中）")

    for metric, pts in judged.items():
        if not pts:
            continue
        reasons.extend(_z_reasons(pts[-1], rules))
        v = _velocity_reason(pts, rules)
        if v:
            reasons.append(v)
        reasons.extend(_crossing_reasons(pts, rules))
        reasons.extend(_special_reasons(pts, rules))

    wasting = _wasting_reason(judged.get("weight", []), judged.get("height", []), rules)
    if wasting:
        reasons.append(wasting)

    for metric, fc in (forecasts or {}).items():
        reasons.extend(forecast_reasons(metric, fc, rules))

    # 数据充分性
    total_points = sum(len(p) for p in judged.values())
    weight_pts = judged.get("weight", [])
    if total_points == 0:
        notes.append("暂无任何生长记录，无法评估")
    elif len(weight_pts) < rules.min_points_for_trend:
        notes.append(f"体重记录仅 {len(weight_pts)} 条，趋势判断置信度低（建议 ≥3 条）")

    if weight_pts:
        stale_days = (now - weight_pts[-1].recorded_at).total_seconds() / 86400.0
        if stale_days > rules.stale_record_days:
            notes.append(f"最近一次体重测量距今 {stale_days:.0f} 天，建议补录后再评估")

    confidence = "high"
    if total_points == 0:
        confidence = "none"
    elif len(weight_pts) < rules.min_points_for_trend or any(
        p.flags for pts in judged.values() for p in pts
    ):
        confidence = "medium"

    level = _worst(r.level for r in reasons) if reasons else ("green" if total_points else "green")
    # 同级内按严重度排序，方便前端直接取第一条展示
    reasons.sort(key=lambda r: (-LEVEL_ORDER[r.level], r.metric))

    return AlertResult(level=level, reasons=reasons, confidence=confidence, data_notes=notes)


def actions_for(result: AlertResult, has_feeding_flag: bool = False) -> list[dict]:
    """按预警等级给出下一步动作，供护理端直接派发随访任务。"""
    lv = result.level
    base: list[dict] = []
    if lv == "red":
        base = [
            {"actor": "family", "priority": "urgent", "text": "48 小时内到新生儿/儿童保健门诊就诊，携带全部生长记录"},
            {"actor": "nurse", "priority": "urgent", "text": "当日电话随访：确认喂养量、尿量、有无呕吐腹泻发热"},
            {"actor": "pediatrician", "priority": "high", "text": "评估器质性疾病、贫血与喂养方式，必要时转诊"},
        ]
    elif lv == "orange":
        base = [
            {"actor": "family", "priority": "high", "text": "1 周内复测身高体重头围，固定同一时段与同一秤具"},
            {"actor": "nurse", "priority": "high", "text": "3 日内随访喂养日记：每日奶量、喂养次数、呛奶与呕吐情况"},
            {"actor": "pediatrician", "priority": "medium", "text": "按随访计划安排门诊复核，核对矫正月龄与标准口径"},
        ]
    elif lv == "yellow":
        base = [
            {"actor": "family", "priority": "medium", "text": "每 2 周测量一次并记录，观察曲线走向是否回到原通道"},
            {"actor": "nurse", "priority": "low", "text": "推送对应月龄喂养与护理要点"},
        ]
    else:
        base = [
            {"actor": "family", "priority": "low", "text": "保持现有喂养与记录节奏，按常规随访计划复测"},
        ]

    if has_feeding_flag and lv in ("yellow", "orange", "red"):
        base.append({"actor": "nurse", "priority": "high",
                     "text": "结合近期喂养困难/拒奶记录，优先排查摄入不足而非测量误差"})
    return base
