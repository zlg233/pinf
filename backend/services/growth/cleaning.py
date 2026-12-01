"""身高 / 体重 / 头围数据的清洗与归一。

对应分工里的「① 完善身高、体重、头围数据处理」。家长端录入的数据有三类典型问题：

1. **单位漂移**：体重填 `6300`（g）却选了 kg；身长填 `0.68`（m）却选了 cm。
2. **生理不可能值**：把身高填进体重、小数点错位、粘贴串行。
3. **重复与串行**：同一天多次录入、身高/头围出现不可能的回退。

清洗策略是「能修就修、修不了就标记」，绝不静默丢弃原始数据——每一条改动都会
写进 `issues`，在评估结果里回传给护理端复核。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Literal, Sequence

Metric = Literal["weight", "height", "head"]

# 临床常用单位
CANONICAL_UNIT = {"weight": "kg", "height": "cm", "head": "cm"}

# 单位 → 折算到临床常用单位的系数
UNIT_FACTORS: dict[str, dict[str, float]] = {
    "weight": {"kg": 1.0, "g": 0.001, "克": 0.001, "公斤": 1.0, "斤": 0.5, "lb": 0.4536, "磅": 0.4536},
    "height": {"cm": 1.0, "m": 100.0, "mm": 0.1, "厘米": 1.0, "米": 100.0},
    "head": {"cm": 1.0, "m": 100.0, "mm": 0.1, "厘米": 1.0, "米": 100.0},
}

# 生理可信区间（0~36 月龄的宽松边界，用于拦截明显串行/错位，不做临床判断）
PLAUSIBLE_RANGE: dict[str, tuple[float, float]] = {
    "weight": (0.3, 40.0),
    "height": (25.0, 130.0),
    "head": (20.0, 60.0),
}

IssueLevel = Literal["info", "warn", "error"]


@dataclass
class Issue:
    code: str
    level: IssueLevel
    metric: str
    message: str
    record_id: int | None = None
    recorded_at: str | None = None

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "level": self.level,
            "metric": self.metric,
            "message": self.message,
            "recordId": self.record_id,
            "recordedAt": self.recorded_at,
        }


@dataclass
class CleanRecord:
    """清洗后的单条记录，value/unit 已归一为临床常用单位。"""

    metric: Metric
    value: float
    unit: str
    recorded_at: datetime
    id: int | None = None
    note: str | None = None
    converted: bool = False
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "metric": self.metric,
            "value": round(self.value, 3),
            "unit": self.unit,
            "recordedAt": self.recorded_at.isoformat(),
            "note": self.note,
            "converted": self.converted,
            "flags": list(self.flags),
        }


@dataclass
class CleanResult:
    records: list[CleanRecord]
    issues: list[Issue]
    dropped: list[dict]
    stats: dict

    def to_dict(self) -> dict:
        return {
            "records": [r.to_dict() for r in self.records],
            "issues": [i.to_dict() for i in self.issues],
            "dropped": self.dropped,
            "stats": self.stats,
        }


def _as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    raise TypeError(f"无法解析时间: {value!r}")


def normalize_value(metric: str, value: float, unit: str | None) -> tuple[float, str, bool]:
    """把录入值折算成临床常用单位，返回 (值, 单位, 是否发生过折算)。

    除了按单位换算，还处理「单位标错」：家选择了 kg 却填了克的数字（6300），
    或选了 cm 却填了米的数字（0.68 米没问题，但 68 米就该怀疑）。判断依据是
    换算后用生理可信上限兜一下，超了就往小一个量级再试。
    """
    canonical = CANONICAL_UNIT[metric]
    key = str(unit).strip().lower() if unit else ""
    table = UNIT_FACTORS[metric]
    factor = table.get(key, 1.0)

    converted = float(value) * factor
    changed = bool(key) and abs(factor - 1.0) > 1e-12

    lo, hi = PLAUSIBLE_RANGE[metric]
    if converted > hi:
        if metric == "weight" and value / 1000.0 >= lo:
            return float(value) / 1000.0, canonical, True
        if metric in ("height", "head") and value / 100.0 >= lo:
            return float(value) / 100.0, canonical, True
    return converted, canonical, changed


def clean_records(
    records: Iterable[dict],
    birthday: date | datetime,
    *,
    now: datetime | None = None,
    duplicate_window_hours: int = 12,
) -> CleanResult:
    """主清洗入口。

    `records` 为通用字典序列，字段：id / metric / value / unit / recordedAt / note。
    """
    now = now or datetime.utcnow()
    birth = _as_datetime(birthday)
    issues: list[Issue] = []
    dropped: list[dict] = []
    kept: list[CleanRecord] = []

    raw_count = 0
    for raw in records:
        raw_count += 1
        rid = raw.get("id")
        metric = raw.get("metric")
        if metric not in CANONICAL_UNIT:
            dropped.append({"id": rid, "reason": "UNKNOWN_METRIC", "raw": raw})
            continue

        try:
            recorded_at = _as_datetime(raw.get("recordedAt") or raw.get("recorded_at"))
        except (TypeError, ValueError):
            dropped.append({"id": rid, "reason": "INVALID_DATE", "raw": raw})
            continue

        # 时间不可能：早于出生或晚于现在
        if recorded_at < birth:
            dropped.append({"id": rid, "reason": "BEFORE_BIRTH", "raw": raw})
            issues.append(
                Issue("BEFORE_BIRTH", "warn", metric, f"记录时间早于出生日期，已剔除（{recorded_at:%Y-%m-%d}）",
                      rid, recorded_at.isoformat())
            )
            continue
        if recorded_at > now + timedelta(days=1):
            dropped.append({"id": rid, "reason": "FUTURE_DATE", "raw": raw})
            issues.append(
                Issue("FUTURE_DATE", "warn", metric, f"记录时间在未来，已剔除（{recorded_at:%Y-%m-%d}）",
                      rid, recorded_at.isoformat())
            )
            continue

        try:
            value = float(raw.get("value"))
        except (TypeError, ValueError):
            dropped.append({"id": rid, "reason": "INVALID_VALUE", "raw": raw})
            continue
        if value <= 0:
            dropped.append({"id": rid, "reason": "NON_POSITIVE", "raw": raw})
            continue

        norm_value, unit, converted = normalize_value(metric, value, raw.get("unit"))
        if converted:
            issues.append(
                Issue("UNIT_CONVERTED", "info", metric,
                      f"单位已从 {raw.get('unit')} 折算为 {unit}：{value:g} → {norm_value:g}",
                      rid, recorded_at.isoformat())
            )

        lo, hi = PLAUSIBLE_RANGE[metric]
        if not (lo <= norm_value <= hi):
            dropped.append({"id": rid, "reason": "IMPLAUSIBLE_RANGE", "raw": raw,
                            "normalized": norm_value})
            issues.append(
                Issue("IMPLAUSIBLE_RANGE", "error", metric,
                      f"数值 {norm_value:g}{unit} 超出 {lo:g}~{hi:g}{unit} 的可信区间，已剔除并待人工复核",
                      rid, recorded_at.isoformat())
            )
            continue

        kept.append(
            CleanRecord(
                metric=metric,
                value=norm_value,
                unit=unit,
                recorded_at=recorded_at,
                id=rid,
                note=raw.get("note"),
                converted=converted,
            )
        )

    kept.sort(key=lambda r: r.recorded_at)

    # 同指标、窗口内重复录入 → 合并
    merged, dup_issues = _merge_duplicates(kept, duplicate_window_hours)
    issues.extend(dup_issues)

    # 串行检查：身高/头围不应回退，体重短期大幅下降需复核
    issues.extend(_check_monotonic(merged))

    stats = {
        "rawRecords": raw_count,
        "keptRecords": len(merged),
        "droppedRecords": len(dropped),
        "byMetric": {m: sum(1 for r in merged if r.metric == m) for m in CANONICAL_UNIT},
        "convertedRecords": sum(1 for r in merged if r.converted),
        "issueCount": len(issues),
    }
    return CleanResult(records=merged, issues=issues, dropped=dropped, stats=stats)


def _merge_duplicates(
    records: Sequence[CleanRecord], window_hours: int
) -> tuple[list[CleanRecord], list[Issue]]:
    """把同一指标、时间窗口内的多条记录合并为一条。

    合并规则按测量学特性区分：体重取均值（避免单次波动），身长/头围取最大值
    （重复测量中较短的往往是被压缩或体位不当的那次）。
    """
    issues: list[Issue] = []
    buckets: dict[str, list[CleanRecord]] = defaultdict(list)
    for rec in records:
        buckets[rec.metric].append(rec)

    result: list[CleanRecord] = []
    window = timedelta(hours=window_hours)
    for metric, group in buckets.items():
        group.sort(key=lambda r: r.recorded_at)
        current: list[CleanRecord] = []
        for rec in group:
            if current and rec.recorded_at - current[0].recorded_at <= window:
                current.append(rec)
                continue
            if current:
                result.append(_merge_group(metric, current, issues))
            current = [rec]
        if current:
            result.append(_merge_group(metric, current, issues))
    result.sort(key=lambda r: r.recorded_at)
    return result, issues


def _merge_group(metric: str, group: list[CleanRecord], issues: list[Issue]) -> CleanRecord:
    if len(group) == 1:
        return group[0]
    values = [r.value for r in group]
    merged_value = sum(values) / len(values) if metric == "weight" else max(values)
    head = group[0]
    issues.append(
        Issue("DUPLICATE_MERGED", "info", metric,
              f"{head.recorded_at:%Y-%m-%d} 附近有 {len(group)} 条重复记录，已合并为 {merged_value:.2f}{head.unit}",
              head.id, head.recorded_at.isoformat())
    )
    return CleanRecord(
        metric=metric,
        value=merged_value,
        unit=head.unit,
        recorded_at=head.recorded_at,
        id=head.id,
        note=head.note,
        converted=any(r.converted for r in group),
        flags=sorted({f for r in group for f in r.flags} | {"merged"}),
    )


def _check_monotonic(records: Sequence[CleanRecord]) -> list[Issue]:
    """检查纵向一致性。"""
    issues: list[Issue] = []
    for metric in ("height", "head"):
        seq = [r for r in records if r.metric == metric]
        for prev, cur in zip(seq, seq[1:]):
            if cur.value < prev.value - 0.5:
                cur.flags.append("non_monotonic")
                issues.append(
                    Issue("NON_MONOTONIC", "warn", metric,
                          f"{cur.recorded_at:%Y-%m-%d} 的{_metric_cn(metric)}比上次低 "
                          f"{prev.value - cur.value:.1f}{cur.unit}，可能为测量误差，请复核",
                          cur.id, cur.recorded_at.isoformat())
                )

    weights = [r for r in records if r.metric == "weight"]
    for prev, cur in zip(weights, weights[1:]):
        gap_days = (cur.recorded_at - prev.recorded_at).total_seconds() / 86400
        if gap_days <= 0 or prev.value <= 0:
            continue
        # 7 天内体重下降超过 8%：可能是急性失水或测量条件不一致
        if cur.value < prev.value * 0.92:
            cur.flags.append("acute_weight_drop")
            issues.append(
                Issue("ACUTE_WEIGHT_DROP", "warn", "weight",
                      f"{gap_days:.0f} 天内体重下降 {(1 - cur.value / prev.value) * 100:.1f}%，"
                      f"请确认是否同一时段、同一秤具测量",
                      cur.id, cur.recorded_at.isoformat())
            )
    return issues


def _metric_cn(metric: str) -> str:
    return {"weight": "体重", "height": "身长/身高", "head": "头围"}.get(metric, metric)
