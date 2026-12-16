"""生长监测与智能预警模块的单元测试。

两种跑法都支持：

    cd backend && python -m pytest services/growth/tests -v     # 有 pytest 时
    cd backend && python services/growth/tests/test_growth.py   # 没有 pytest 也能跑

重点验证「算得对」而不是「跑得通」：每个断言都对着一个可以手算复核的数值。
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services.growth import cleaning, forecast, risk, standards, validation  # noqa: E402
from services.growth import care_bridge, feeding_context, llm, notify, rules  # noqa: E402
from services.growth.alerts import MetricPoint, evaluate  # noqa: E402
from services.growth.rules import AlertRules  # noqa: E402
from services.growth.service import evaluate_baby  # noqa: E402

BIRTH = datetime(2026, 5, 1)
DUE = datetime(2026, 7, 10)
NOW = datetime(2026, 12, 1)
GW = 30.0


# ---------------------------------------------------------------------------
# 1. Z 分数
# ---------------------------------------------------------------------------

def test_zscore_at_median_is_zero():
    """测到中位数时 Z 必须正好是 0。"""
    for metric in ("weight", "height", "head"):
        median = standards.value_at_z("who", metric, "male", 6.0, 0.0)
        assert abs(standards.z_score(median, "who", metric, "male", 6.0).z) < 1e-9


def test_zscore_known_reference_values():
    """WHO 男孩 6 月龄：7.63kg / 67.6cm / 43.3cm 都接近 50th，Z 应在 ±0.3 内。"""
    assert abs(standards.z_score(7.63, "who", "weight", "male", 6).z) < 0.05
    assert abs(standards.z_score(67.6, "who", "height", "male", 6).z) < 0.3
    assert abs(standards.z_score(43.3, "who", "head", "male", 6).z) < 0.3


def test_percentile_roundtrip():
    """Z ↔ 百分位 必须可逆。"""
    for z in (-4.0, -3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0):
        assert abs(standards.percentile_to_z(standards.z_to_percentile(z)) - z) < 1e-6


def test_percentile_reference_points():
    """经典切点对拍：-1.881 ≈ 3%，-1.645 ≈ 5%，1.282 ≈ 90%。"""
    assert abs(standards.percentile_to_z(3) + 1.881) < 0.01
    assert abs(standards.percentile_to_z(5) + 1.645) < 0.01
    assert abs(standards.percentile_to_z(90) - 1.282) < 0.01


def test_out_of_standard_range_raises():
    """WHO 表只到 36 月，48 月必须明确报错而不是悄悄外推。"""
    try:
        standards.z_score(15.0, "who", "weight", "male", 48)
    except standards.OutOfStandardRange:
        return
    raise AssertionError("超出覆盖范围时应抛 OutOfStandardRange")


def test_extreme_branch_is_continuous():
    """|Z|>3 的分段校正不能让曲线在 3SD 处跳变。"""
    m3 = standards.value_at_z("who", "weight", "male", 6, 3.0)
    below = standards.z_score(m3 - 0.001, "who", "weight", "male", 6).z
    above = standards.z_score(m3 + 0.001, "who", "weight", "male", 6).z
    assert abs(below - 3.0) < 0.01 and abs(above - 3.0) < 0.01


def test_z_band_labels():
    assert standards.z_band(-3.5)[1] == "red"
    assert standards.z_band(-2.5)[1] == "orange"
    assert standards.z_band(-1.5)[1] == "yellow"
    assert standards.z_band(0.0)[1] == "green"
    assert standards.z_band(2.5)[1] == "yellow"
    assert standards.z_band(3.5)[1] == "orange"


# ---------------------------------------------------------------------------
# 2. 数据清洗
# ---------------------------------------------------------------------------

def test_unit_conversion():
    """6300 标成 kg 其实是 g；0.68 标成 cm 其实是 m。"""
    assert cleaning.normalize_value("weight", 6300, "kg")[0] == 6.3
    assert cleaning.normalize_value("height", 0.68, "m")[0] == 68.0
    assert cleaning.normalize_value("weight", 500, "g")[0] == 0.5
    assert cleaning.normalize_value("weight", 13.2, "斤")[0] == 6.6


def test_clean_drops_impossible_and_future():
    records = [
        {"id": 1, "metric": "weight", "value": 6.5, "unit": "kg", "recordedAt": "2026-11-01"},
        {"id": 2, "metric": "weight", "value": 61.5, "unit": "cm", "recordedAt": "2026-09-01"},  # 串行
        {"id": 3, "metric": "weight", "value": 7.0, "unit": "kg", "recordedAt": "2027-01-01"},   # 未来
        {"id": 4, "metric": "weight", "value": 6.6, "unit": "kg", "recordedAt": "2026-04-01"},   # 早于出生
        {"id": 5, "metric": "weight", "value": 0, "unit": "kg", "recordedAt": "2026-10-01"},     # 空值
    ]
    result = cleaning.clean_records(records, BIRTH, now=NOW)
    assert [r.id for r in result.records] == [1]
    assert result.stats["droppedRecords"] == 4
    codes = {i.code for i in result.issues}
    assert {"FUTURE_DATE", "BEFORE_BIRTH", "IMPLAUSIBLE_RANGE"} <= codes


def test_duplicate_merge_weight_avg_length_max():
    records = [
        {"id": 1, "metric": "weight", "value": 6.4, "unit": "kg", "recordedAt": "2026-11-01T08:00:00"},
        {"id": 2, "metric": "weight", "value": 6.6, "unit": "kg", "recordedAt": "2026-11-01T10:00:00"},
        {"id": 3, "metric": "height", "value": 63.0, "unit": "cm", "recordedAt": "2026-11-01T08:00:00"},
        {"id": 4, "metric": "height", "value": 64.2, "unit": "cm", "recordedAt": "2026-11-01T08:30:00"},
    ]
    result = cleaning.clean_records(records, BIRTH, now=NOW)
    weight = next(r for r in result.records if r.metric == "weight")
    height = next(r for r in result.records if r.metric == "height")
    assert abs(weight.value - 6.5) < 1e-9   # 体重取均值
    assert abs(height.value - 64.2) < 1e-9  # 身长取最大值


def test_non_monotonic_flagged():
    records = [
        {"id": 1, "metric": "height", "value": 60.0, "unit": "cm", "recordedAt": "2026-10-01"},
        {"id": 2, "metric": "height", "value": 58.0, "unit": "cm", "recordedAt": "2026-10-20"},
    ]
    result = cleaning.clean_records(records, BIRTH, now=NOW)
    assert any(i.code == "NON_MONOTONIC" for i in result.issues)
    assert "non_monotonic" in next(r for r in result.records if r.id == 2).flags


# ---------------------------------------------------------------------------
# 3. 预警规则
# ---------------------------------------------------------------------------

def _pt(metric="weight", x=5.0, value=6.8, z=0.0, day=0, usable=True):
    return MetricPoint(
        metric=metric, x=x, value=value, recorded_at=NOW - timedelta(days=30 - day),
        age_months=x, z=z, percentile=standards.z_to_percentile(z) if z is not None else None,
        usable=usable,
    )


def test_single_point_z_levels():
    assert evaluate({"weight": [_pt(z=-3.4)]}).level == "red"
    assert evaluate({"weight": [_pt(z=-2.4)]}).level == "orange"
    assert evaluate({"weight": [_pt(z=-1.4)]}).level == "yellow"
    assert evaluate({"weight": [_pt(z=-0.4)]}).level == "green"
    assert evaluate({"weight": [_pt(z=2.4)]}).level == "yellow"


def test_worst_reason_wins():
    result = evaluate({"weight": [_pt(z=-2.4, day=30)], "head": [_pt("head", value=40, z=-3.2, day=30)]})
    assert result.level == "red"
    assert {r.code for r in result.reasons} >= {"Z_MODERATE_LOW", "Z_SEVERE_LOW"}


def test_velocity_deficit_triggers():
    """24 天只长 70g（≈2.9 g/天）远低于同龄期望，必须报红色增速不足。"""
    pts = [_pt(value=5.0, z=-1.0, day=6), _pt(value=5.07, z=-1.1, day=30)]
    result = evaluate({"weight": pts})
    assert any(r.code == "VELOCITY_SEVERE" for r in result.reasons)


def test_velocity_ignores_short_span():
    """间隔不足 14 天不做增速判断，避免单次波动误报。"""
    pts = [_pt(value=5.0, z=-1.0, day=25), _pt(value=5.02, z=-1.05, day=30)]
    result = evaluate({"weight": pts})
    assert not any("VELOCITY" in r.code for r in result.reasons)


def test_centile_crossing_triggers():
    pts = [_pt(value=6.5, z=-0.2, day=6), _pt(value=6.2, z=-0.9, day=20), _pt(value=6.0, z=-1.7, day=30)]
    result = evaluate({"weight": pts})
    assert "CENTILE_CROSSING" in {r.code for r in result.reasons}


def test_wasting_detects_weight_height_gap():
    """体重 Z 比身长 Z 低 1.2 SD → 疑似消瘦。"""
    pts = {
        "weight": [_pt(value=6.0, z=-1.4)],
        "height": [_pt("height", value=64.0, z=-0.2)],
    }
    result = evaluate(pts)
    assert "WASTING_SUSPECT" in {r.code for r in result.reasons}


def test_unusable_points_excluded_from_grading():
    """被标为疑似测量误差的点不能把整体判成红色。"""
    pts = [_pt(value=6.8, z=0.1, day=10), _pt(value=58.0, z=-2.4, day=20, usable=False)]
    result = evaluate({"height": pts})
    assert result.level == "green"
    assert any("疑似测量误差" in n for n in result.data_notes)


def test_forecast_break_rule():
    fc = {"points": [{"z": -1.9}, {"z": -2.1}, {"z": -2.3}], "currentZ": -1.8, "horizonWeeks": 4}
    result = evaluate({"weight": [_pt(z=-1.8)]}, forecasts={"weight": fc})
    assert "FORECAST_BREAK" in {r.code for r in result.reasons}


def test_thresholds_are_configurable():
    strict = AlertRules.from_dict({"z": {"mild_low": -0.5}})
    assert evaluate({"weight": [_pt(z=-0.6)]}, rules=strict).level == "yellow"
    assert evaluate({"weight": [_pt(z=-0.6)]}).level == "green"


# ---------------------------------------------------------------------------
# 4. 趋势预测
# ---------------------------------------------------------------------------

def test_forecast_detects_decline():
    pts = [_pt(value=5.0 + i * 0.01, z=-1.0 - i * 0.3, day=i * 10) for i in range(6)]
    fc = forecast.forecast_metric(pts, "who", "male")
    assert fc.trend_label == "下降"
    assert "下降" in fc.verdict
    assert len(fc.points) == 4


def test_forecast_flat_when_stable():
    pts = [_pt(value=6.8, z=0.02 + i * 0.001, day=i * 10) for i in range(6)]
    fc = forecast.forecast_metric(pts, "who", "male")
    assert fc.trend_label == "平稳"


def test_forecast_needs_three_points():
    pts = [_pt(day=0), _pt(day=20)]
    fc = forecast.forecast_metric(pts, "who", "male")
    assert fc.trend_label == "数据不足"
    assert "暂不做趋势预测" in fc.verdict


def test_forecast_slope_is_clamped():
    """极端斜率必须被截断，否则外推会给出荒谬的数字。"""
    pts = [_pt(value=5.0, z=1.5, day=0), _pt(value=5.2, z=0.0, day=10), _pt(value=5.3, z=-3.0, day=20)]
    fc = forecast.forecast_metric(pts, "who", "male")
    assert abs(fc.slope_per_week) <= forecast.MAX_ABS_SLOPE + 1e-9
    assert fc.notes


# ---------------------------------------------------------------------------
# 5. 综合风险
# ---------------------------------------------------------------------------

def test_risk_growth_red_is_high():
    assert risk.assess_risk("red").level == "high"


def test_risk_growth_ok_but_severe_feeding_is_high():
    """曲线还没掉、喂养已经严重异常 —— 这类最容易被漏掉。"""
    feeding = risk.FeedingContext(poor_feeding_days=10, breast_refusal=True, intake_mismatch=True)
    assert risk.assess_risk("yellow", feeding).level == "high"


def test_risk_orange_plus_feeding_is_high():
    feeding = risk.FeedingContext(poor_feeding_days=5, choking=True)
    assert risk.assess_risk("orange", feeding).level == "high"


def test_risk_clean_is_normal():
    assert risk.assess_risk("green").level == "normal"


def test_risk_single_mild_is_watch():
    assert risk.assess_risk("yellow").level == "watch"


def test_risk_development_delay_is_watch():
    dev = risk.DevelopmentContext(motor_delay=True)
    assert risk.assess_risk("green", None, dev).level == "watch"


# ---------------------------------------------------------------------------
# 6. 标准数据自检
# ---------------------------------------------------------------------------

def test_who_passes_selfcheck():
    assert validation.is_usable("who") is True


def test_fenton_passes_with_override_and_flags_broken_table():
    """Fenton 2013 覆盖表生效后应通过自检；若临时注入异常数据，自检仍能拦下。"""
    assert validation.is_usable("fenton") is True

    orig_table = validation.LMS_TABLE
    broken = dict(orig_table)
    broken[("fenton", "weight", "male")] = [(40.0, 1.0, 1677.0, 0.1)]
    validation.LMS_TABLE = broken
    try:
        issues = validation.validate_standard("fenton")
        assert any(i["code"] == "ANCHOR_MISMATCH" for i in issues)
    finally:
        validation.LMS_TABLE = orig_table
        validation._validation_cache.clear()


def test_service_uses_fenton_when_valid_and_falls_back_when_broken():
    """Fenton 可用时早产儿按 Fenton 评估；模拟自检不通过时自动降级 WHO + 矫正月龄。"""
    ok_res = evaluate_baby(
        birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
        records=[{"metric": "weight", "value": 3.05, "unit": "kg", "recordedAt": "2026-07-05"}],
        with_narrative=False, now=datetime(2026, 8, 1),
    )
    assert ok_res["standard"]["standard"] == "fenton"
    assert ok_res["standard"]["axisUnit"] == "week"

    orig_cache = dict(validation._validation_cache)
    validation._validation_cache["fenton"] = [
        {"code": "ANCHOR_MISMATCH", "severity": "error", "message": "mock broken"}
    ]
    try:
        fallback_res = evaluate_baby(
            birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
            records=[{"metric": "weight", "value": 3.05, "unit": "kg", "recordedAt": "2026-07-05"}],
            with_narrative=False, now=datetime(2026, 8, 1),
        )
        assert fallback_res["standard"]["standard"] == "who"
        assert fallback_res["standard"]["fallback"]["from"] == "fenton"
        assert fallback_res["standard"]["axis"] == "corrected"
    finally:
        validation._validation_cache.clear()
        validation._validation_cache.update(orig_cache)


# ---------------------------------------------------------------------------
# 7. 端到端
# ---------------------------------------------------------------------------

def _healthy_records():
    plan = [
        ("2026-05-01", 1.25, 38.0, 27.0),
        ("2026-08-03", 4.00, 53.8, 36.7),
        ("2026-09-02", 4.70, 57.7, 38.7),
        ("2026-10-03", 5.52, 60.9, 40.2),
        ("2026-11-02", 6.24, 63.4, 41.3),
        ("2026-11-28", 6.82, 65.1, 42.1),
    ]
    out = []
    for d, w, h, hc in plan:
        out += [
            {"metric": "weight", "value": w, "unit": "kg", "recordedAt": d},
            {"metric": "height", "value": h, "unit": "cm", "recordedAt": d},
            {"metric": "head", "value": hc, "unit": "cm", "recordedAt": d},
        ]
    return out


def test_end_to_end_healthy_is_green():
    result = evaluate_baby(
        birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
        records=_healthy_records(), with_narrative=False, now=NOW,
    )
    assert result["alert"]["level"] == "green"
    assert result["risk"]["level"] == "normal"
    assert result["profile"]["isPremature"] is True
    assert result["profile"]["correctedMonths"] < result["profile"]["actualMonths"]


def test_end_to_end_growth_failure_is_flagged():
    records = [
        {"metric": "weight", "value": 3.85, "unit": "kg", "recordedAt": "2026-08-03"},
        {"metric": "weight", "value": 4.50, "unit": "kg", "recordedAt": "2026-09-02"},
        {"metric": "weight", "value": 4.85, "unit": "kg", "recordedAt": "2026-10-03"},
        {"metric": "weight", "value": 4.98, "unit": "kg", "recordedAt": "2026-11-02"},
        {"metric": "weight", "value": 5.05, "unit": "kg", "recordedAt": "2026-11-28"},
    ]
    result = evaluate_baby(
        birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
        records=records,
        feeding={"poor_feeding_days": 18, "breast_refusal": True},
        with_narrative=False, now=NOW,
    )
    assert result["alert"]["level"] == "red"
    assert result["risk"]["level"] == "high"
    assert result["forecast"]["weight"]["trendLabel"] == "下降"
    assert result["actions"][0]["priority"] == "urgent"


def test_narrative_falls_back_without_key(monkeypatch=None):
    """没有配置密钥时，解读必须降级而不是报错。"""
    import os
    old = os.environ.pop("DEEPSEEK_API_KEY", None)
    try:
        result = evaluate_baby(
            birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
            records=_healthy_records(), with_narrative=True, now=NOW,
        )
        assert result["narrative"]["source"] == "template"
        assert result["narrative"]["summary"]
    finally:
        if old is not None:
            os.environ["DEEPSEEK_API_KEY"] = old


# ---------------------------------------------------------------------------
# 8. 喂养日记聚合
# ---------------------------------------------------------------------------

def _feed_log(day_offset: int, ref: datetime, **kw) -> dict:
    base = {
        "recordDate": (ref.date() - timedelta(days=day_offset)).isoformat(),
        "poorFeeding": False, "refusal": False, "choking": False,
        "vomitingCount": 0, "totalVolumeMl": None,
    }
    base.update(kw)
    return base


def test_feeding_aggregates_consecutive_poor_days():
    ref = datetime(2026, 12, 1)
    logs = [_feed_log(i, ref, poorFeeding=True) for i in range(5)]
    ctx, ev = feeding_context.build_feeding_context(logs, reference_date=ref.date(), latest_weight_kg=5.0)
    assert ctx.poor_feeding_days == 5
    assert ev["consecutivePoorFeedingDays"] == 5


def test_feeding_single_refusal_not_counted():
    """偶发一次拒奶属正常波动，要求两天以上才计入。"""
    ref = datetime(2026, 12, 1)
    logs = [_feed_log(1, ref, refusal=True), _feed_log(2, ref)]
    ctx, _ = feeding_context.build_feeding_context(logs, reference_date=ref.date(), latest_weight_kg=5.0)
    assert ctx.breast_refusal is False

    logs.append(_feed_log(3, ref, refusal=True))
    ctx, _ = feeding_context.build_feeding_context(logs, reference_date=ref.date(), latest_weight_kg=5.0)
    assert ctx.breast_refusal is True


def test_feeding_flags_intake_mismatch_by_weight():
    """5kg 的宝宝期望 750ml/日，实测 470ml（63%）应判为奶量与生长不匹配。"""
    ref = datetime(2026, 12, 1)
    logs = [_feed_log(i, ref, totalVolumeMl=470) for i in range(5)]
    ctx, ev = feeding_context.build_feeding_context(logs, reference_date=ref.date(), latest_weight_kg=5.0)
    assert ctx.intake_mismatch is True
    assert ev["intake"]["expectedMlPerDay"] == 750.0
    assert abs(ev["intake"]["ratio"] - 0.627) < 0.01


def test_feeding_ignores_missing_volume():
    """漏记奶量不能被当成「没吃」——只有 1 天有奶量时不下不匹配结论。"""
    ref = datetime(2026, 12, 1)
    logs = [_feed_log(0, ref, totalVolumeMl=600)] + [_feed_log(i, ref) for i in range(1, 5)]
    ctx, ev = feeding_context.build_feeding_context(logs, reference_date=ref.date(), latest_weight_kg=5.0)
    assert ctx.intake_mismatch is False
    assert ev["intake"]["daysWithVolume"] == 1


def test_feeding_no_records_returns_none():
    ctx, ev = feeding_context.build_feeding_context([], reference_date=date(2026, 12, 1))
    assert ctx is None and ev == {}


def test_development_stale_assessment_excluded():
    ref = datetime(2026, 12, 1)
    old = [{"assessedAt": (ref - timedelta(days=200)).isoformat(), "languageDelay": True}]
    ctx, ev = feeding_context.build_development_context(old, reference_date=ref.date())
    assert ctx is None and ev.get("stale") is True


def test_development_takes_latest_within_window():
    ref = datetime(2026, 12, 1)
    items = [
        {"assessedAt": (ref - timedelta(days=150)).isoformat(), "languageDelay": True},
        {"assessedAt": (ref - timedelta(days=10)).isoformat(), "motorDelay": True},
    ]
    ctx, ev = feeding_context.build_development_context(items, reference_date=ref.date())
    assert ctx.motor_delay is True
    assert ctx.language_delay is False     # 旧评估的结论不再叠加
    assert ev["assessedAt"] == (ref - timedelta(days=10)).date().isoformat()


def test_feeding_context_drives_risk_to_high():
    """曲线尚可但连续喂养困难 + 拒奶 + 摄入不足，应当被判为高风险。"""
    ref = datetime(2026, 12, 1)
    logs = [_feed_log(i, ref, poorFeeding=True, refusal=True, totalVolumeMl=430) for i in range(6)]
    ctx, _ = feeding_context.build_feeding_context(logs, reference_date=ref.date(), latest_weight_kg=5.0)
    assert risk.assess_risk("yellow", ctx).level == "high"


# ---------------------------------------------------------------------------
# 9. 与照护计划的风险等级打通
# ---------------------------------------------------------------------------

def test_bridge_takes_more_severe_side():
    assert care_bridge.merge_levels("red", "green")["level"] == "red"
    assert care_bridge.merge_levels("green", "orange")["level"] == "orange"
    assert care_bridge.merge_levels("yellow", "green")["level"] == "yellow"


def test_bridge_marks_divergence():
    merged = care_bridge.merge_levels("red", "green")
    assert merged["diverged"] is True
    assert "生长监测" in merged["reason"]


def test_bridge_same_level_not_diverged():
    merged = care_bridge.merge_levels("orange", "orange")
    assert merged["diverged"] is False
    assert merged["reason"] is None


def test_bridge_handles_missing_side():
    assert care_bridge.merge_levels("orange", None)["level"] == "orange"
    assert care_bridge.merge_levels(None, "red")["level"] == "red"
    assert care_bridge.merge_levels(None, None)["level"] == "green"


def test_bridge_color_is_single_source():
    assert care_bridge.LEVEL_COLOR == rules.LEVEL_COLOR
    assert care_bridge.LEVEL_LABEL == rules.LEVEL_LABEL
    assert care_bridge.LEVEL_RANK == rules.LEVEL_ORDER
    for level, color in (("green", "#2E9E5B"), ("yellow", "#E8B23A"),
                         ("orange", "#E8823A"), ("red", "#D94A4A")):
        assert care_bridge.merge_levels(level, None)["color"] == color


def test_checkin_maps_volume_and_refusal():
    ref = date(2026, 12, 1)
    logs = [_feed_log(i, datetime(2026, 12, 1), totalVolumeMl=500, refusal=(i < 2)) for i in range(5)]
    checkin = care_bridge.to_care_plan_checkin(logs, reference_date=ref)
    assert checkin["daily_milk_ml"] == 500.0
    assert checkin["refused_meals_count"] == 2


def test_checkin_omits_keys_without_data():
    """没记录就不给键，避免 care_plan 把 0 当成「今天没吃」。"""
    checkin = care_bridge.to_care_plan_checkin([], reference_date=date(2026, 12, 1))
    assert checkin == {}


def test_checkin_computes_milk_drop():
    ref = date(2026, 12, 1)
    logs = [_feed_log(i, datetime(2026, 12, 1), totalVolumeMl=700 if i >= 3 else 500)
            for i in range(7)]
    checkin = care_bridge.to_care_plan_checkin(logs, reference_date=ref)
    assert "milk_drop_percent" in checkin
    assert checkin["milk_drop_percent"] > 0


def test_checkin_omits_refusal_when_recent_window_empty():
    """只有 10 天前历史记录而近 3 天无日记时，不应输出 refused_meals_count。"""
    ref = date(2026, 12, 1)
    logs = [_feed_log(10, datetime(2026, 12, 1), totalVolumeMl=500, refusal=True)]
    checkin = care_bridge.to_care_plan_checkin(logs, reference_date=ref)
    assert "refused_meals_count" not in checkin


def test_checkin_counts_only_consecutive_refusal():
    """只在近 3 天内按连续拒奶计数，避免非连续误触发红灯。"""
    ref_dt = datetime(2026, 12, 1)
    ref = ref_dt.date()

    # 今天拒奶、昨天正常、前天拒奶 -> 仅连续 1 天
    gap_logs = [
        _feed_log(0, ref_dt, refusal=True),
        _feed_log(1, ref_dt, refusal=False),
        _feed_log(2, ref_dt, refusal=True),
    ]
    assert care_bridge.to_care_plan_checkin(gap_logs, reference_date=ref)["refused_meals_count"] == 1

    # 今天正常、昨天和前天拒奶 -> 当前未连续拒奶，返回 0
    recovered_logs = [
        _feed_log(0, ref_dt, refusal=False),
        _feed_log(1, ref_dt, refusal=True),
        _feed_log(2, ref_dt, refusal=True),
    ]
    assert care_bridge.to_care_plan_checkin(recovered_logs, reference_date=ref)["refused_meals_count"] == 0

    # 今天缺失记录、昨天和前天连续拒奶 -> 从最近有记录日（昨天）起算连续 2 天
    missing_today_logs = [
        _feed_log(1, ref_dt, refusal=True),
        _feed_log(2, ref_dt, refusal=True),
    ]
    assert care_bridge.to_care_plan_checkin(missing_today_logs, reference_date=ref)["refused_meals_count"] == 2


# ---------------------------------------------------------------------------
# 10. 标准覆盖范围显式化
# ---------------------------------------------------------------------------

def test_coverage_reports_range_and_out_of_range():
    # 足月儿，做到 40 月龄，超出 WHO 0~36 月的覆盖范围
    records = [
        {"metric": "weight", "value": 10.0, "unit": "kg", "recordedAt": "2027-06-01"},
        {"metric": "weight", "value": 14.0, "unit": "kg", "recordedAt": "2028-06-01"},
        {"metric": "weight", "value": 15.0, "unit": "kg", "recordedAt": "2029-05-01"},
    ]
    result = evaluate_baby(
        birthday=date(2026, 1, 1), gender="男",
        records=records, with_narrative=False, now=datetime(2029, 6, 1),
    )
    cov = result["coverage"]
    assert cov["ranges"]["weight"]["max"] == 36.0
    assert cov["byMetric"]["weight"]["outOfCoverage"] >= 1
    assert cov["partial"] is True
    assert any("超出标准覆盖范围" in w for w in cov["warnings"])


def test_coverage_clean_when_all_in_range():
    result = evaluate_baby(
        birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
        records=_healthy_records(), with_narrative=False, now=NOW,
    )
    assert result["coverage"]["partial"] is False


# ---------------------------------------------------------------------------
# 11. 预警推送适配
# ---------------------------------------------------------------------------

def test_notify_skips_green():
    assert notify.build_alert_notification(
        baby_id=1, baby_name="小满", alert={"level": "green"}) is None


def test_notify_red_is_immediate():
    p = notify.build_alert_notification(
        baby_id=1, baby_name="小满",
        alert={"level": "red", "reasons": [{"title": "体重增速严重不足"}]},
        risk={"label": "高风险"}, now=datetime(2026, 12, 9, 10, 0),
    )
    assert p.channel == "immediate"
    assert p.scheduled_at is None
    assert "高风险" in p.body


def test_notify_orange_is_scheduled_same_day():
    p = notify.build_alert_notification(
        baby_id=1, baby_name="小满",
        alert={"level": "orange", "reasons": [{"title": "体重增速不足"}]},
        now=datetime(2026, 12, 9, 10, 0),
    )
    assert p.channel == "same_day"
    assert p.scheduled_at.startswith("2026-12-09T11:00")


def test_notify_clips_wechat_field_length():
    """微信 thing 字段超 20 字会被整条拒收，这里必须截断并匹配日程提醒模板字段。"""
    long_title = "体重" * 20
    p = notify.build_alert_notification(
        baby_id=1,
        baby_name="小满宝宝超级长昵称测试名称",
        alert={"level": "red", "reasons": [{"title": long_title}]},
        now=datetime(2026, 12, 9, 10, 5),
    )
    assert set(p.data.keys()) == {"thing1", "thing2", "thing3", "time8"}
    assert len(p.data["thing1"]) <= notify.THING_MAX
    assert len(p.data["thing2"]) <= notify.THING_MAX
    assert len(p.data["thing3"]) <= notify.THING_MAX
    assert p.data["time8"] == "2026年12月09日 10:05"


def test_notify_dedupe_key_includes_date():
    p = notify.build_alert_notification(
        baby_id=1, baby_name="小满", alert={"level": "red", "reasons": [{"title": "x"}]},
        now=datetime(2026, 12, 9, 10, 0),
    )
    assert p.dedupe_key == "growth_alert:1:red:2026-12-09"


def test_should_push_only_on_escalation():
    assert notify.should_push(None, "yellow") is True
    assert notify.should_push("orange", "red") is True
    assert notify.should_push("orange", "yellow") is False
    assert notify.should_push("red", "red") is False


# ---------------------------------------------------------------------------
# 12. LLM 动态配置、线程安全 LRU+TTL 缓存与降级脱敏
# ---------------------------------------------------------------------------

def test_llm_reads_flask_config_dynamically():
    """Flask app.config 中的 DeepSeek 配置应优先于模块导入期默认值生效。"""
    import os
    from flask import Flask

    llm.clear_cache()
    app = Flask(__name__)
    app.config["DEEPSEEK_API_KEY"] = "flask-cfg-key"
    app.config["DEEPSEEK_MODEL"] = "deepseek-chat-test"
    app.config["DEEPSEEK_BASE_URL"] = "https://mock.deepseek.local/v1"

    captured = {}
    orig_post = llm._post
    old_env_key = os.environ.pop("DEEPSEEK_API_KEY", None)

    def fake_post(payload, key):
        captured["key"] = key
        captured["model"] = payload.get("model")
        captured["base"] = llm._base_url()
        return {
            "model": payload.get("model"),
            "usage": {"total_tokens": 12},
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "content": (
                        '{"headline":"结论","summary":"体重 Z=0.10",'
                        '"familyTips":["继续喂养"],"nurseNote":"常规随访","watchPoints":["体重增速"]}'
                    )
                },
            }],
        }

    llm._post = fake_post
    try:
        with app.app_context():
            assert llm.available() is True
            out = llm.narrate({"alert": {"level": "green"}, "metrics": {}}, use_cache=False)
            assert out["source"] == "llm"
            assert captured["key"] == "flask-cfg-key"
            assert captured["model"] == "deepseek-chat-test"
            assert captured["base"] == "https://mock.deepseek.local/v1"
    finally:
        llm._post = orig_post
        llm.clear_cache()
        if old_env_key is not None:
            os.environ["DEEPSEEK_API_KEY"] = old_env_key


def test_llm_cache_deepcopy_lru_and_ttl():
    """缓存需深拷贝隔离、超出上限按 LRU 淘汰、过期按 TTL 失效。"""
    import os
    import time

    llm.clear_cache()
    old_env_key = os.environ.get("DEEPSEEK_API_KEY")
    os.environ["DEEPSEEK_API_KEY"] = "test-key-cache"
    orig_post = llm._post
    orig_max = llm._CACHE_MAX
    orig_ttl = llm._CACHE_TTL_SECONDS
    calls = {"n": 0}

    def fake_post(payload, key):
        calls["n"] += 1
        return {
            "model": "deepseek-flash",
            "usage": {"total_tokens": calls["n"]},
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "content": (
                        '{"headline":"h","summary":"s ' + str(calls["n"]) + '",'
                        '"familyTips":["tip1"],"nurseNote":"n","watchPoints":["w1"]}'
                    )
                },
            }],
        }

    llm._post = fake_post
    try:
        f1 = {"id": 1}
        f2 = {"id": 2}
        f3 = {"id": 3}

        # 深拷贝隔离：修改返回体不能污染缓存
        res1 = llm.narrate(f1, use_cache=True)
        res1["familyTips"].append("mutated")
        res1_cached = llm.narrate(f1, use_cache=True)
        assert res1_cached["cached"] is True
        assert "mutated" not in res1_cached["familyTips"]
        assert calls["n"] == 1

        # LRU 淘汰：容量为 2，访问 f2 -> 再访问 f1 使其变成最新 -> 写入 f3 应淘汰 f2
        llm.clear_cache()
        calls["n"] = 0
        llm._CACHE_MAX = 2
        llm.narrate(f1, use_cache=True)
        llm.narrate(f2, use_cache=True)
        llm.narrate(f1, use_cache=True)  # refresh f1
        llm.narrate(f3, use_cache=True)  # evicts f2
        assert calls["n"] == 3
        llm.narrate(f1, use_cache=True)
        assert calls["n"] == 3  # f1 still cached
        llm.narrate(f2, use_cache=True)
        assert calls["n"] == 4  # f2 was evicted

        # TTL 过期
        llm.clear_cache()
        calls["n"] = 0
        llm._CACHE_MAX = 10
        llm._CACHE_TTL_SECONDS = 0.05
        llm.narrate(f1, use_cache=True)
        time.sleep(0.08)
        res_expired = llm.narrate(f1, use_cache=True)
        assert calls["n"] == 2
        assert res_expired.get("cached") is not True
    finally:
        llm._post = orig_post
        llm._CACHE_MAX = orig_max
        llm._CACHE_TTL_SECONDS = orig_ttl
        llm.clear_cache()
        if old_env_key is None:
            os.environ.pop("DEEPSEEK_API_KEY", None)
        else:
            os.environ["DEEPSEEK_API_KEY"] = old_env_key


def test_llm_error_reason_is_sanitized():
    """模型调用抛异常降级时，不能把底层 URL/密钥等异常原文暴露到响应 reason。"""
    import os

    llm.clear_cache()
    old_env_key = os.environ.get("DEEPSEEK_API_KEY")
    os.environ["DEEPSEEK_API_KEY"] = "test-key-err"
    orig_post = llm._post

    def failing_post(payload, key):
        raise ValueError("secret-internal-endpoint-token-leak")

    llm._post = failing_post
    try:
        res = llm.narrate({"alert": {"level": "green"}, "metrics": {}}, use_cache=False)
        assert res["source"] == "template"
        assert "secret-internal-endpoint-token-leak" not in res["reason"]
    finally:
        llm._post = orig_post
        llm.clear_cache()
        if old_env_key is None:
            os.environ.pop("DEEPSEEK_API_KEY", None)
        else:
            os.environ["DEEPSEEK_API_KEY"] = old_env_key


# ---------------------------------------------------------------------------

def _run_all() -> int:
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL  {name}\n        {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ERROR {name}\n        {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
