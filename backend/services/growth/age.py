"""月龄、矫正月龄与胎龄（PMA）换算。

与前端 `domain/growthCurve/age.ts` 保持同一口径，保证「前端画的图」和
「后端判的级」用的是同一条时间轴：

- 实际月龄 = (记录日期 - 出生日期) / 30.44
- 矫正月龄 = 以预产期（或 40 周 - 出生孕周 推算）为起点的月龄
- PMA 周龄  = 出生孕周 + 出生后实际周龄（Fenton 曲线横轴）
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

MS_PER_DAY = 86400.0
DAYS_PER_MONTH = 30.44
WEEKS_PER_MONTH = 4.33
PREMATURE_WEEKS = 37.0


@dataclass(frozen=True)
class BabyProfile:
    birthday: date | datetime
    gender: str = "男"
    gestational_weeks: float | None = None
    due_date: date | datetime | None = None

    @property
    def gender_key(self) -> str:
        return "female" if str(self.gender).strip() in ("女", "female", "F", "f") else "male"


@dataclass(frozen=True)
class RecordAge:
    actual_months: float
    corrected_months: float
    pma_weeks: float | None
    age_days: float


def _to_dt(value: date | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime(value.year, value.month, value.day)


def resolve_prematurity(baby: BabyProfile) -> tuple[bool, bool, float | None]:
    """返回 (是否早产, 孕周是否由预产期推算, 出生孕周)。"""
    gw = baby.gestational_weeks
    if gw is not None and 20 <= gw <= 45:
        return gw < PREMATURE_WEEKS, False, float(gw)

    if baby.due_date is not None:
        weeks_before_due = (_to_dt(baby.due_date) - _to_dt(baby.birthday)).days / 7.0
        birth_weeks = 40.0 - weeks_before_due
        return birth_weeks < PREMATURE_WEEKS, True, birth_weeks

    return False, False, None


def _corrected_birth(baby: BabyProfile) -> datetime:
    birth = _to_dt(baby.birthday)
    if baby.due_date is not None:
        return _to_dt(baby.due_date)
    gw = baby.gestational_weeks
    if gw is not None:
        return birth + timedelta(days=(40.0 - gw) * 7)
    return birth


def record_age(baby: BabyProfile, recorded_at: date | datetime) -> RecordAge:
    at = _to_dt(recorded_at)
    birth = _to_dt(baby.birthday)
    age_days = max(0.0, (at - birth).total_seconds() / MS_PER_DAY)

    corrected_birth = _corrected_birth(baby)
    corrected_days = max(0.0, (at - corrected_birth).total_seconds() / MS_PER_DAY)

    pma: float | None = None
    _, _, birth_weeks = resolve_prematurity(baby)
    if birth_weeks is not None:
        pma = birth_weeks + age_days / 7.0

    return RecordAge(
        actual_months=age_days / DAYS_PER_MONTH,
        corrected_months=corrected_days / DAYS_PER_MONTH,
        pma_weeks=pma,
        age_days=age_days,
    )


def current_age(baby: BabyProfile, now: datetime | None = None) -> RecordAge:
    return record_age(baby, now or datetime.utcnow())


def choose_standard(
    baby: BabyProfile,
    pma_weeks: float | None,
    preferred: str | None = None,
) -> tuple[str, str]:
    """选择生长标准，返回 (标准, 时间轴口径说明)。

    规则与前端一致：早产儿且 PMA 落在 Fenton 覆盖区间（23~50 周）时优先 Fenton，
    超过 50 周（≈ 矫正月龄 2.3 月以后）回落 WHO 并用矫正月龄。
    """
    if preferred in ("who", "fenton"):
        return preferred, "手动指定"

    is_premature, _, _ = resolve_prematurity(baby)
    if is_premature and pma_weeks is not None and 23 <= pma_weeks <= 50:
        return "fenton", "早产儿 · Fenton 胎龄曲线"
    if is_premature:
        return "who", "早产儿 · 超 Fenton 区间后按矫正月龄接 WHO"
    return "who", "足月儿 · 实际月龄 WHO"
