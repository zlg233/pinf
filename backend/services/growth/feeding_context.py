"""把喂养日记与发育评估的原始记录，聚合成风险引擎要的信号。

上一版的风险引擎接的是「人工填好的布尔值」，等于把最需要判断的活留给了护理端。
这一版把它们算出来：

- **连续喂养困难天数**：从最近一天往前数，连续几天被标记为喂养困难。
- **奶量与生长不匹配**：用「实际每公斤日奶量」对比同龄期望值现算，而不是让人去猜。
  早产儿出院后常见期望是 150 ml/(kg·d)，低于 80% 视为摄入不足。

这些函数只吃普通字典，不碰数据库，便于单测，也便于护理端离线校验。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Iterable, Sequence

from .risk import DevelopmentContext, FeedingContext

# 早产儿/婴儿期常用期望能量对应的奶量参考：150 ml/(kg·d)
EXPECTED_ML_PER_KG_PER_DAY = 150.0
# 低于期望的这个比例即认为「奶量与生长不匹配」
INTAKE_MISMATCH_RATIO = 0.80

WINDOW_DAYS = 7            # 判定拒奶/呛奶/呕吐的观察窗
INTAKE_WINDOW_DAYS = 7     # 估算日均奶量取最近几天
DEV_WINDOW_DAYS = 90       # 发育评估的有效期


def _as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value)).date()
    except ValueError:
        return None


@dataclass
class IntakeSummary:
    expected_ml_per_day: float | None
    actual_ml_per_day: float | None
    ratio: float | None
    days_with_volume: int
    basis_weight_kg: float | None


def summarize_intake(
    logs: Sequence[dict],
    *,
    reference_date: date,
    latest_weight_kg: float | None,
    window_days: int = INTAKE_WINDOW_DAYS,
    expected_ml_per_kg: float = EXPECTED_ML_PER_KG_PER_DAY,
) -> IntakeSummary:
    """估算「每公斤日奶量」并与同龄期望对比。

    只统计有奶量记录的天数，不把「没记录」当成「没吃」——这是家长端数据最容易
    踩的坑：漏记比少吃常见得多，用零填充会凭空造出一堆营养不良。
    """
    start = reference_date - timedelta(days=window_days - 1)
    volumes = []
    for log in logs:
        d = _as_date(log.get("recordDate") or log.get("record_date"))
        vol = log.get("totalVolumeMl") or log.get("total_volume_ml")
        if d is None or vol is None:
            continue
        if start <= d <= reference_date:
            try:
                v = float(vol)
            except (TypeError, ValueError):
                continue
            if v > 0:
                volumes.append(v)

    expected = None
    ratio = None
    if latest_weight_kg and latest_weight_kg > 0:
        expected = expected_ml_per_kg * float(latest_weight_kg)

    actual = sum(volumes) / len(volumes) if volumes else None
    if expected and actual is not None:
        ratio = actual / expected

    return IntakeSummary(
        expected_ml_per_day=None if expected is None else round(expected, 1),
        actual_ml_per_day=None if actual is None else round(actual, 1),
        ratio=None if ratio is None else round(ratio, 3),
        days_with_volume=len(volumes),
        basis_weight_kg=latest_weight_kg,
    )


def build_feeding_context(
    logs: Iterable[dict],
    *,
    reference_date: date | None = None,
    latest_weight_kg: float | None = None,
    window_days: int = WINDOW_DAYS,
) -> tuple[FeedingContext | None, dict]:
    """返回 (喂养上下文, 证据摘要)。无记录时返回 (None, {})，不参与打分。"""
    items = [dict(x) for x in logs if x]
    if not items:
        return None, {}

    dated = []
    for log in items:
        d = _as_date(log.get("recordDate") or log.get("record_date"))
        if d is not None:
            dated.append((d, log))
    if not dated:
        return None, {}
    dated.sort(key=lambda x: x[0])

    ref = reference_date or dated[-1][0]
    latest = dated[-1][0]

    # 窗口锚点：正常情况下锚定在「今天」；如果最后一次记录已经很旧（超过一个窗口），
    # 就锚定在最后一次记录上，并标记数据陈旧。
    # 理由：护理端更想知道「上次记录时是什么状态」，而不是因为家长十天没记就假装没数据。
    stale = False
    days_since_last = (ref - latest).days
    if days_since_last > window_days:
        stale = True
        anchor = latest
    else:
        anchor = ref

    start = anchor - timedelta(days=window_days - 1)

    window = [(d, l) for d, l in dated if start <= d <= anchor]
    if not window:
        return None, {}

    # 同一天多条 → 取最新那条（后补的通常更准）
    by_day: dict[date, dict] = {}
    for d, l in window:
        by_day[d] = l

    def day_flag(flag: str) -> bool:
        return any(bool(l.get(flag)) for l in by_day.values())

    # 连续喂养困难天数：从 ref 往前逐日回溯，遇到「无记录」即视为中断
    poor_days = 0
    cursor = anchor
    while cursor >= start:
        log = by_day.get(cursor)
        if log is None:
            break
        if not bool(log.get("poorFeeding") or log.get("poor_feeding")):
            break
        poor_days += 1
        cursor -= timedelta(days=1)

    vomiting_total = sum(int(l.get("vomitingCount") or l.get("vomiting_count") or 0)
                         for l in by_day.values())
    vomiting_days = sum(1 for l in by_day.values()
                        if int(l.get("vomitingCount") or l.get("vomiting_count") or 0) > 0)
    choking_days = sum(1 for l in by_day.values() if bool(l.get("choking")))

    intake = summarize_intake(
        [l for _, l in window], reference_date=anchor, latest_weight_kg=latest_weight_kg
    )
    mismatch = intake.ratio is not None and intake.ratio < INTAKE_MISMATCH_RATIO

    ctx = FeedingContext(
        poor_feeding_days=poor_days,
        # 单次拒奶很常见（比如厌奶期），要求窗口内出现过至少两次才计入
        breast_refusal=sum(1 for l in by_day.values() if bool(l.get("refusal"))) >= 2,
        # 呛奶偶发不算异常，反复呛奶才提示吞咽协调问题
        choking=choking_days >= 2,
        vomiting=vomiting_total >= 3 or vomiting_days >= 2,
        intake_mismatch=mismatch,
    )

    evidence = {
        "windowDays": window_days,
        "anchorDate": anchor.isoformat(),
        "stale": stale,
        "daysSinceLastRecord": days_since_last,
        "daysWithRecord": len(by_day),
        "consecutivePoorFeedingDays": poor_days,
        "refusalDays": sum(1 for l in by_day.values() if bool(l.get("refusal"))),
        "chokingDays": choking_days,
        "vomitingTotal": vomiting_total,
        "intake": {
            "expectedMlPerDay": intake.expected_ml_per_day,
            "actualMlPerDay": intake.actual_ml_per_day,
            "ratio": intake.ratio,
            "daysWithVolume": intake.days_with_volume,
            "basisWeightKg": intake.basis_weight_kg,
        },
    }
    return ctx, evidence


def build_development_context(
    assessments: Iterable[dict],
    *,
    reference_date: date | None = None,
    window_days: int = DEV_WINDOW_DAYS,
) -> tuple[DevelopmentContext | None, dict]:
    """取最近一次有效期内的发育评估。超过 90 天视为过期，不参与判定。"""
    items = []
    for a in assessments or []:
        if not a:
            continue
        d = _as_date(a.get("assessedAt") or a.get("assessed_at"))
        if d is not None:
            items.append((d, a))
    if not items:
        return None, {}
    items.sort(key=lambda x: x[0])
    d, latest = items[-1]
    ref = reference_date or d
    if (ref - d).days > window_days:
        return None, {"stale": True, "lastAssessedAt": d.isoformat(), "windowDays": window_days}

    ctx = DevelopmentContext(
        motor_delay=bool(latest.get("motorDelay") or latest.get("motor_delay")),
        fine_motor_delay=bool(latest.get("fineMotorDelay") or latest.get("fine_motor_delay")),
        language_delay=bool(latest.get("languageDelay") or latest.get("language_delay")),
        social_delay=bool(latest.get("socialDelay") or latest.get("social_delay")),
        abnormal_signs=bool(latest.get("abnormalSigns") or latest.get("abnormal_signs")),
    )
    evidence = {
        "assessedAt": d.isoformat(),
        "correctedAgeMonths": latest.get("correctedAgeMonths") or latest.get("corrected_age_months"),
        "assessedBy": latest.get("assessedBy") or latest.get("assessed_by"),
        "flags": {k: v for k, v in {
            "motor": ctx.motor_delay, "fineMotor": ctx.fine_motor_delay,
            "language": ctx.language_delay, "social": ctx.social_delay,
            "abnormalSigns": ctx.abnormal_signs,
        }.items() if v},
    }
    return ctx, evidence
