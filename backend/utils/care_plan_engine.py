"""早产儿个性化护理计划确定性医学规则引擎。

核心设计原则（方案 C 第一层）：
- 所有硬医学指标（矫正月龄、S1~S4 阶段切换与能力门槛、每日参考奶量与 200 mL/(kg·d) 安全上限、
  周增重速率、绿/橙/红三级风险分级与红线熔断）全部由确定性纯函数计算，零幻觉、100% 可单测。
- 生成结构化的标准《本周 5 大重点》与《阶段 6 固定栏位 + 打卡清单》，既作为 AI 个性化润色层的严格安全边界，
  又在 AI 未配置或超时时作为 0 延迟兜底方案直接返回。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

TEMPLATES_PATH = Path(__file__).resolve().parent / "preterm_care_templates.json"

HIGH_RISK_COMPLICATIONS = {
    "severe_brain_injury",
    "bpd",
    "rop_3_plus",
    "nec_surgery",
    "重度脑损伤",
    "支气管肺发育不良",
    "BPD",
    "ROP3期以上",
}


@lru_cache(maxsize=1)
def load_preterm_templates() -> dict[str, Any]:
    return json.loads(TEMPLATES_PATH.read_text(encoding="utf-8"))


def _to_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        return date.fromisoformat(raw[:10])
    return None


def _months_and_days(from_date: date, to_date: date) -> tuple[int, int]:
    if to_date <= from_date:
        return 0, 0
    months = 0
    cur = from_date
    while True:
        year = cur.year + (cur.month // 12)
        month = (cur.month % 12) + 1
        # 处理月末日期（如 1月31日 -> 2月28日）
        next_month_first = date(year, month, 1)
        next_next_first = date(year + (month // 12), (month % 12) + 1, 1)
        last_day = (next_next_first - timedelta(days=1)).day
        candidate = date(year, month, min(cur.day, last_day))
        if candidate <= to_date:
            months += 1
            cur = candidate
        else:
            break
    return months, (to_date - cur).days


def _format_age_text(months: int, days: int) -> str:
    if months <= 0:
        return f"{max(0, days)}天"
    return f"{months}月{days:02d}天"


def calculate_age_metrics(baby: dict[str, Any], reference_date: date | None = None) -> dict[str, Any]:
    ref = _to_date(reference_date) or date.today()
    birthday = _to_date(baby.get("birthday")) or ref
    due_date = _to_date(baby.get("due_date") or baby.get("dueDate"))
    gest_weeks = baby.get("gestational_weeks") or baby.get("gestationalWeeks")
    if gest_weeks is not None:
        gest_weeks = int(gest_weeks)

    actual_months, actual_days = _months_and_days(birthday, ref)
    actual_total_days = max(0, (ref - birthday).days)
    is_premature = bool((gest_weeks is not None and gest_weeks < 37) or due_date is not None)

    if is_premature:
        if due_date is not None:
            expected_term_date = due_date
        elif gest_weeks is not None:
            expected_term_date = birthday + timedelta(days=(40 - gest_weeks) * 7)
        else:
            expected_term_date = birthday

        if ref >= expected_term_date:
            corr_months, corr_days = _months_and_days(expected_term_date, ref)
            corr_post_term_days = (ref - expected_term_date).days
        else:
            corr_months, corr_days = 0, 0
            corr_post_term_days = (ref - expected_term_date).days

        if gest_weeks is not None:
            corrected_gestational_weeks = round(gest_weeks + actual_total_days / 7.0, 1)
        else:
            corrected_gestational_weeks = round(40.0 + (ref - expected_term_date).days / 7.0, 1)
    else:
        corr_months, corr_days = actual_months, actual_days
        corr_post_term_days = actual_total_days
        corrected_gestational_weeks = round(40.0 + actual_total_days / 7.0, 1)

    # 5.1-01：矫正评价持续至 2 岁（24月）；胎龄 <28 周者持续至 3 岁（36月）
    cutoff_months = 36 if (gest_weeks is not None and gest_weeks < 28) else 24
    use_corrected = is_premature and actual_months < cutoff_months
    effective_months = corr_months if use_corrected else actual_months
    effective_days = corr_days if use_corrected else actual_days

    return {
        "referenceDate": ref.isoformat(),
        "isPremature": is_premature,
        "useCorrectedAge": use_corrected,
        "birthGestationalWeeks": gest_weeks,
        "correctedGestationalWeeks": corrected_gestational_weeks,
        "isPreTerm40": corrected_gestational_weeks < 40.0,
        "actualMonths": actual_months,
        "actualDays": actual_days,
        "actualText": _format_age_text(actual_months, actual_days),
        "correctedMonths": corr_months,
        "correctedDays": corr_days,
        "correctedText": _format_age_text(corr_months, corr_days) if corrected_gestational_weeks >= 40.0 else f"矫正胎龄 {corrected_gestational_weeks} 周",
        "effectiveMonths": effective_months,
        "effectiveDays": effective_days,
        "correctedPostTermDays": corr_post_term_days,
    }


def classify_nutrition_risk(baby: dict[str, Any], profile: dict[str, Any], age_metrics: dict[str, Any]) -> str:
    """按 3.4 与 5.5 判定高 / 中 / 低危营养与随访等级。"""
    override = (profile.get("nutrition_risk_level") or profile.get("nutritionRiskLevel") or "").strip().lower()
    if override in ("high", "medium", "low"):
        return override

    gest_weeks = age_metrics.get("birthGestationalWeeks")
    birth_weight_g = profile.get("birth_weight_g") or profile.get("birthWeightG")
    complications = set(profile.get("complications") or [])

    is_high = (
        (gest_weeks is not None and gest_weeks < 28)
        or (birth_weight_g is not None and float(birth_weight_g) < 1000)
        or bool(complications & HIGH_RISK_COMPLICATIONS)
    )
    if is_high:
        # 3.4-03：矫正 12 月龄后连续 2 次生长发育评估正常，可由高危转低危管理
        if age_metrics["effectiveMonths"] >= 12 and int(profile.get("consecutive_normal_assessments") or 0) >= 2:
            return "low"
        return "high"

    is_medium = (
        (gest_weeks is not None and gest_weeks < 34)
        or (birth_weight_g is not None and float(birth_weight_g) < 2000)
    )
    if is_medium:
        return "medium"
    return "low"


def resolve_stage(age_metrics: dict[str, Any], capabilities: dict[str, Any] | None = None) -> dict[str, Any]:
    """按矫正月龄与 8.6 能力门槛双重判定 S1~S4 阶段。"""
    templates = load_preterm_templates()
    rules = templates["transitionRules"]
    caps = capabilities or {}
    months = age_metrics["effectiveMonths"]

    if months < 3:
        calendar_code = "S1"
    elif months < 6:
        calendar_code = "S2"
    elif months < 12:
        calendar_code = "S3"
    else:
        calendar_code = "S4"

    order = ["S1", "S2", "S3", "S4"]
    target_idx = order.index(calendar_code)
    actual_idx = target_idx
    deferred_reason = None

    # 8.6-02：月龄与能力不一致时以能力为准（当家长明确勾选能力为 False 时不升级阶段，延后 2 周再评）
    for step_idx in range(1, target_idx + 1):
        code = order[step_idx]
        rule = rules.get(code)
        if not rule:
            continue
        cap_key = rule["capabilityKey"]
        if cap_key in caps and caps[cap_key] is False:
            actual_idx = step_idx - 1
            deferred_reason = rule["deferReason"]
            break

    return {
        "stageCode": order[actual_idx],
        "calendarStageCode": calendar_code,
        "stageDeferred": actual_idx < target_idx,
        "stageDeferredReason": deferred_reason,
    }


def _normalize_weight_kg(value: float, unit: str | None) -> float:
    u = (unit or "kg").strip().lower()
    if u in ("g", "克", "gram", "grams"):
        return float(value) / 1000.0
    # 防呆：如果单位写 kg 但数值 > 50（如误填 2500），自动按克换算
    val = float(value)
    return val / 1000.0 if val > 50 else val


def compute_growth_and_milk_metrics(
    stage_code: str,
    age_metrics: dict[str, Any],
    profile: dict[str, Any],
    growth_records: list[dict[str, Any]],
) -> dict[str, Any]:
    templates = load_preterm_templates()
    stage = templates["stages"][stage_code]
    feed_ref = stage["feedingReference"]

    weights: list[tuple[date, float]] = []
    heights: list[tuple[date, float]] = []
    heads: list[tuple[date, float]] = []

    for rec in growth_records or []:
        metric = (rec.get("metric") or "").strip().lower()
        rec_date = _to_date(rec.get("recorded_at") or rec.get("recordedAt"))
        if rec_date is None or rec.get("value") is None:
            continue
        if metric == "weight":
            weights.append((rec_date, _normalize_weight_kg(float(rec["value"]), rec.get("unit"))))
        elif metric in ("height", "length"):
            heights.append((rec_date, float(rec["value"])))
        elif metric in ("head", "head_circumference"):
            heads.append((rec_date, float(rec["value"])))

    weights.sort(key=lambda x: x[0])
    heights.sort(key=lambda x: x[0])
    heads.sort(key=lambda x: x[0])

    birth_weight_g = profile.get("birth_weight_g") or profile.get("birthWeightG")
    latest_weight_kg = weights[-1][1] if weights else (float(birth_weight_g) / 1000.0 if birth_weight_g else None)

    weight_gain_g_per_day = None
    weight_gain_g_per_week = None
    weight_gain_g_per_kg_day = None
    weight_span_days = None

    if len(weights) >= 2:
        prev_date, prev_kg = weights[-2]
        curr_date, curr_kg = weights[-1]
        span = (curr_date - prev_date).days
        if span > 0:
            weight_span_days = span
            delta_g = (curr_kg - prev_kg) * 1000.0
            weight_gain_g_per_day = round(delta_g / span, 1)
            weight_gain_g_per_week = round(weight_gain_g_per_day * 7.0, 1)
            avg_kg = max(0.5, (prev_kg + curr_kg) / 2.0)
            weight_gain_g_per_kg_day = round(weight_gain_g_per_day / avg_kg, 1)

    head_gain_cm_per_week = None
    if len(heads) >= 2:
        prev_date, prev_cm = heads[-2]
        curr_date, curr_cm = heads[-1]
        span = (curr_date - prev_date).days
        if span > 0:
            head_gain_cm_per_week = round(((curr_cm - prev_cm) / span) * 7.0, 2)

    # 5.2 各阶段每日参考总奶量计算（严格遵守 200 mL/(kg·d) 安全硬上限）
    recommended_milk = None
    if stage_code in ("S1", "S2") and latest_weight_kg:
        safety_cap = round(latest_weight_kg * feed_ref["safetyCapMlPerKg"])
        min_ml = round(latest_weight_kg * feed_ref["mlPerKgMin"])
        max_ml = min(safety_cap, round(latest_weight_kg * feed_ref["mlPerKgMax"]))
        fortified_max = min(safety_cap, round(latest_weight_kg * feed_ref["fortifiedMlPerKgMax"]))
        recommended_milk = {
            "min": min_ml,
            "max": max_ml,
            "fortifiedMax": fortified_max,
            "safetyCap": safety_cap,
            "frequency": feed_ref["frequency"],
        }
    elif stage_code in ("S3", "S4"):
        safety_cap = round(latest_weight_kg * 200) if latest_weight_kg else feed_ref["fixedMaxMl"]
        recommended_milk = {
            "min": feed_ref["fixedMinMl"],
            "max": min(safety_cap, feed_ref["fixedMaxMl"]),
            "fortifiedMax": min(safety_cap, feed_ref["fixedMaxMl"]),
            "safetyCap": safety_cap,
            "frequency": feed_ref["frequency"],
        }

    return {
        "latestWeightKg": round(latest_weight_kg, 3) if latest_weight_kg is not None else None,
        "latestHeightCm": round(heights[-1][1], 1) if heights else None,
        "latestHeadCm": round(heads[-1][1], 1) if heads else None,
        "weightSpanDays": weight_span_days,
        "weightGainGPerDay": weight_gain_g_per_day,
        "weightGainGPerWeek": weight_gain_g_per_week,
        "weightGainGPerKgDay": weight_gain_g_per_kg_day,
        "headGainCmPerWeek": head_gain_cm_per_week,
        "growthStandard": "Fenton 早产儿生长曲线（≤40周）" if age_metrics["isPreTerm40"] else "WHO 0–5 岁儿童生长标准（>40周）",
        "recommendedDailyMilkMl": recommended_milk,
    }


def detect_risk_signals(
    stage_code: str,
    age_metrics: dict[str, Any],
    profile: dict[str, Any],
    metrics: dict[str, Any],
    checkin: dict[str, Any],
) -> list[dict[str, str]]:
    """按模块 3.3 与 7.2 逐项核查红线与橙色预警。"""
    templates = load_preterm_templates()
    growth_ref = templates["stages"][stage_code]["growthReference"]
    signals: list[dict[str, str]] = []
    c = checkin or {}

    def add(level: str, code: str, title: str, action: str) -> None:
        signals.append({"level": level, "code": code, "title": title, "action": action})

    # ── 1. 体温（3.3） ──
    temp = c.get("temperature_c") if c.get("temperature_c") is not None else c.get("temperatureC")
    if temp is not None:
        t = float(temp)
        if t < 36.0 or t > 37.5:
            add("red", "abnormal_temperature_red", f"腋温异常（{t:.1f}℃）", "体温 <36.0℃ 或 >37.5℃ 属早产儿红色信号，请立即就医排查感染或低体温。")
        elif (36.0 <= t <= 36.4) or (37.3 <= t <= 37.5):
            add("orange", "abnormal_temperature_orange", f"体温临界（{t:.1f}℃）", "检查穿衣包裹与室温（24–26℃），30–60 分钟后复测腋温并持续记录。")

    # ── 2. 呼吸（3.3 & 7.2） ──
    resp_rate = c.get("respiratory_rate") if c.get("respiratory_rate") is not None else c.get("respiratoryRate")
    breathing_flag = (c.get("breathing_issue") or c.get("breathingIssue") or "").strip().lower()
    if (resp_rate is not None and float(resp_rate) > 60) or breathing_flag in ("apnea_over_10s", "cyanosis", "retractions", "severe"):
        add("red", "respiratory_distress_red", "呼吸急促或呼吸困难/发绀/呼吸暂停", "持续呼吸 >60 次/分、三凹征、口唇发绀或呼吸暂停 >10 秒，须立即急诊就医。")
    elif breathing_flag in ("fast_during_feeding", "mild_pause", "mild"):
        add("orange", "respiratory_feeding_orange", "喂奶时呼吸稍快或需停顿休息", "采用半卧位分段慢喂、更换慢流量奶嘴，每 20–30 mL 停顿拍嗝观察，48 小时内复评。")

    # ── 3. 精神反应与神经信号（3.3 & 7.2） ──
    spirit = (c.get("mental_state") or c.get("mentalState") or "").strip().lower()
    if spirit in ("hard_to_wake", "seizure", "shrill_cry", "abnormal_tone", "red"):
        add("red", "mental_state_red", "精神反应差/难唤醒/惊厥或肌张力异常", "属于高危神经与感染红色信号，暂停居家观察，立即送医。")
    elif spirit in ("drowsy_but_wakable", "orange"):
        add("orange", "mental_state_orange", "嗜睡但可唤醒、吸吮偏弱", "密切监测体温、摄入奶量与湿尿布数，若加重或连续拒奶立即就医。")

    # ── 4. 奶量摄入与拒奶（5.6 & 7.2） ──
    refused = int(c.get("refused_meals_count") or c.get("refusedMealsCount") or 0)
    daily_milk = c.get("daily_milk_ml") if c.get("daily_milk_ml") is not None else c.get("dailyMilkMl")
    milk_drop_pct = float(c.get("milk_drop_percent") or c.get("milkDropPercent") or 0)
    weight_kg = metrics.get("latestWeightKg")

    ml_per_kg = (float(daily_milk) / weight_kg) if (daily_milk is not None and weight_kg and weight_kg > 0) else None
    if refused >= 2 or milk_drop_pct >= 50 or (ml_per_kg is not None and stage_code in ("S1", "S2") and ml_per_kg < 100):
        add("red", "milk_refusal_red", "连续拒奶或 24h 奶量严重不足", "连续 ≥2 餐拒奶、摄入不足平时一半或 <100 mL/(kg·d)，易致低血糖与脱水，请立即就医。")
    elif 20 <= milk_drop_pct < 50 or (ml_per_kg is not None and stage_code in ("S1", "S2") and ml_per_kg < 120):
        add("orange", "low_milk_intake_orange", "近期奶量摄入偏低（下降 20%–30% 或 <120 mL/kg）", "排查鼻塞、鹅口疮与奶嘴流速；改少量多次喂养并开启 3 天喂养日记，48 小时无改善及时随访。")

    # ── 5. 喂养时长、吸吮吞咽、呛奶与呕吐腹胀（5.6 & 7.2） ──
    feed_min = c.get("feeding_duration_minutes") if c.get("feeding_duration_minutes") is not None else c.get("feedingDurationMinutes")
    fatigue_red = bool(c.get("feeding_pallor_or_sweating") or c.get("feedingPallorOrSweating"))
    if (feed_min is not None and float(feed_min) > 40 and fatigue_red):
        add("red", "feeding_exhaustion_red", "喂养超 40 分钟伴面色苍白/出汗/气促", "提示心肺负荷或严重喂养不耐受，请暂停强喂并立即就医。")
    elif feed_min is not None and float(feed_min) > 30:
        add("orange", "prolonged_feeding", f"单次喂养时长偏长（{int(feed_min)} 分钟）", "单次喂养控制在 20–30 分钟内；采用乳房塑形/支持性慢喂或挤奶补授，避免吸吮过度耗能。")

    sucking = (c.get("sucking_issue") or c.get("suckingIssue") or "").strip().lower()
    if sucking in ("uncoordinated_at_4m", "desaturation", "red"):
        add("red", "sucking_coordination_red", "吸吮-吞咽-呼吸严重不协调或喂养时发绀", "请立即前往新生儿随访/吞咽康复门诊专科评估。")
    elif sucking in ("weak_or_intermittent", "leaking", "orange"):
        add("orange", "sucking_difficulty", "吸吮无力、漏奶或吃吃停停（喂养困难）", "调整交叉式/半卧位 45° 托稳头颈，尝试喂前口腔按摩与分段拍嗝，记录 3 天喂养日记。")

    choking_week = int(c.get("choking_per_week") or c.get("chokingPerWeek") or 0)
    choking_cyanosis = bool(c.get("choking_with_cyanosis") or c.get("chokingWithCyanosis"))
    if choking_cyanosis or choking_week >= 2:
        add("red", "choking_red", "呛奶后呼吸异常/发绀或每周呛奶 ≥2 次", "存在误吸与吸入性肺炎高风险，请立即就医评估吞咽与气道。")
    elif choking_week == 1:
        add("orange", "choking_orange", "本周出现呛奶（1 次）", "喂奶保持半卧位 45°、奶嘴充满奶液水平慢喂，更换慢流速奶嘴并每 20–30 mL 停顿拍嗝。")

    vomit = (c.get("vomiting_issue") or c.get("vomitingIssue") or "").strip().lower()
    if vomit in ("bile_or_blood", "hard_abdomen", "bloody_stool", "red"):
        add("red", "vomiting_abdomen_red", "呕吐含胆汁/血性、腹胀硬或伴血便", "警惕消化道梗阻或坏死性小肠结肠炎（NEC），立即急诊就医。")
    elif vomit in ("frequent_large", "projectile_good_spirit", "bloating_constipation", "orange"):
        add("orange", "vomiting_orange", "频繁大量吐奶或轻中度腹胀/排便异常", "喂后竖抱 20–30 分钟或上半身抬高 30°（勿俯卧睡眠），切勿强迫追喂，48 小时复评。")

    # ── 6. 尿量与皮肤（3.3 & 7.2） ──
    diapers = c.get("wet_diapers_per_day") if c.get("wet_diapers_per_day") is not None else c.get("wetDiapersPerDay")
    dehydration = bool(c.get("dehydration_signs") or c.get("dehydrationSigns"))
    if dehydration or (diapers is not None and int(diapers) <= 3):
        add("red", "urine_dehydration_red", "尿量明显减少或伴前囟凹陷/口唇干燥", "提示明显脱水风险，请立即就医。")
    elif diapers is not None and int(diapers) < 6:
        add("orange", "urine_low_orange", f"每日湿尿布偏少（{int(diapers)} 片，参考 ≥6 片）", "核查全天实际摄入奶量与冲调比例，记录 24 小时出入量。")

    skin = (c.get("skin_issue") or c.get("skinIssue") or "").strip().lower()
    if skin in ("severe_jaundice", "petechiae", "mottled_cold", "infected_rash", "red"):
        add("red", "skin_red", "重度黄染、出血点、皮肤发花冰冷或皮疹化脓伴发热", "请立即儿科/新生儿科急诊就诊。")
    elif skin in ("mild_jaundice", "mild_eczema_diaper_rash", "orange"):
        add("orange", "skin_orange", "轻度黄染或红臀/湿疹反复", "加强便后温水清洁与氧化锌护臀、温和保湿霜护理，持续不退预约门诊复查。")

    # ── 7. 体重与头围生长趋势（6.2 / 6.4 / 6.5 / 7.2） ──
    span = metrics.get("weightSpanDays")
    gain_week = metrics.get("weightGainGPerWeek")
    gain_kg_day = metrics.get("weightGainGPerKgDay")
    discharge_weight_g = profile.get("discharge_weight_g") or profile.get("dischargeWeightG")
    latest_weight_kg = metrics.get("latestWeightKg")

    if discharge_weight_g and latest_weight_kg and (latest_weight_kg * 1000.0) < float(discharge_weight_g) * 0.9:
        add("red", "weight_drop_10pct_red", "当前体重较出院体重下降超过 10%", "属于严重营养与脱水红色信号，请立即就医评估。")
    elif span is not None and span >= 5 and gain_week is not None and gain_week <= 0:
        add("red", "weight_stagnant_or_loss", "近期体重持续不增或下降", "早产儿连续体重不增或下降属红色预警，请立即前往门诊排查摄入不足或潜在疾病。")
    elif gain_week is not None and span is not None and span >= 5:
        if age_metrics["isPreTerm40"] and gain_kg_day is not None and gain_kg_day < 15.0:
            add("orange", "slow_weight_gain", f"矫正 40 周前增重偏慢（{gain_kg_day} g/(kg·d)，参考 15–20）", "复核每日总奶量与母乳强化剂/早产儿配方执行情况，开启 3 天喂养日记并预约 2 周内随访。")
        elif not age_metrics["isPreTerm40"] and gain_week < growth_ref["orangeMinGramsPerWeek"]:
            add("orange", "slow_weight_gain", f"近期周均增重偏慢（约 {gain_week} g/周，低于阶段警戒线 {growth_ref['orangeMinGramsPerWeek']} g/周）", "复核实际摄入总奶量、强化方案与喂养损耗（吐奶/喂养疲劳），记录 3 天喂养日记并在 2 周内门诊复评。")

    head_week = metrics.get("headGainCmPerWeek")
    if head_week is not None and head_week > 1.25:
        add("red", "head_rapid_growth_red", f"头围增长过快（{head_week} cm/周，>1.25 cm/周）", "需警惕脑积水等颅内异常，请立即前往专科就医复查头颅超声。")
    elif head_week is not None and head_week < 0.15 and stage_code in ("S1", "S2"):
        add("orange", "head_slow_growth_orange", f"近期头围增速偏缓（{head_week} cm/周）", "建议固定同一测量人复核头围，并在下次随访时请医生重点评估神经发育。")

    curve_shift = (c.get("percentile_shift") or c.get("percentileShift") or "").strip().lower()
    if curve_shift in ("drop_2_bands", "below_p3"):
        add("red", "growth_curve_red", "生长曲线向下跨越 ≥2 个百分位带或低于 P3", "提示显著生长偏离，请及时就诊评估营养、内分泌与慢性疾病。")
    elif curve_shift in ("drop_1_band", "above_p90_fast"):
        add("orange", "growth_curve_orange", "生长曲线跨越 1 个百分位带或 >P90 过快追赶", "预约随访复核能量密度与身长别体重，避免追赶不足或过度喂养。")

    return signals


def _build_followup_and_vaccine_advice(
    age_metrics: dict[str, Any],
    risk_category: str,
    risk_level: str,
    profile: dict[str, Any],
    upcoming_appointment: dict[str, Any] | None,
) -> str:
    ref = date.fromisoformat(age_metrics["referenceDate"])
    discharge_date = _to_date(profile.get("discharge_date") or profile.get("dischargeDate"))
    corr_m = age_metrics["effectiveMonths"]
    actual_m = age_metrics["actualMonths"]
    parts: list[str] = []

    if risk_level == "red":
        return "当前命中红色就医信号：请立即前往新生儿科或儿科急诊就诊，携带近 3 天喂养与体温呼吸记录、生长曲线及出院小结，24 小时内回访复核。"

    if discharge_date and (ref - discharge_date).days <= 14 and not upcoming_appointment:
        parts.append("【首次随访必办】宝宝刚出院未满 2 周，请务必在出院后 2 周内（高危儿 1–2 周内）完成首次门诊随访。")

    if risk_level == "orange":
        parts.append("【橙色升级随访】请在居家强化调整 48 小时内复评症状，并预约 2 周内早产儿专科随访（携带 3 天喂养日记与体重曲线）。")

    # 3.4 常规随访频次
    if risk_category == "high":
        if corr_m < 1:
            freq = "高危儿矫正 1 月龄内建议每 2 周随访 1 次"
        elif corr_m <= 6:
            freq = "高危儿矫正 1–6 月龄建议每月随访 1 次（含体格曲线与神经发育评估）"
        elif corr_m <= 12:
            freq = "高危儿矫正 7–12 月龄建议每 2 个月随访 1 次"
        else:
            freq = "高危儿矫正 13–24 月龄建议每 3 个月随访 1 次"
    else:
        if corr_m <= 6:
            freq = "低/中危儿矫正 6 月龄内建议每 1–2 个月随访 1 次"
        elif corr_m <= 12:
            freq = "矫正 7–12 月龄建议每 2–3 个月随访 1 次"
        else:
            freq = "矫正 12 月龄后建议至少每半年随访 1 次"
    parts.append(f"常规随访节奏：{freq}。")

    if upcoming_appointment and upcoming_appointment.get("scheduledAt"):
        sched = str(upcoming_appointment["scheduledAt"])[:10]
        clinic = upcoming_appointment.get("clinic") or "医院"
        parts.append(f"已预约近期随访：{sched}（{clinic}）。")

    # 3.2 实际出生月龄疫苗提醒
    birth_weight_g = profile.get("birth_weight_g") or profile.get("birthWeightG")
    if actual_m <= 1 and birth_weight_g and float(birth_weight_g) < 2500:
        parts.append("疫苗提示：卡介苗需待体重 >2.5 kg 且矫正胎龄 ≥37 周病情稳定后补种；其余疫苗出院后按实际出生月龄及时接种。")
    elif actual_m >= 6:
        parts.append(f"疫苗提示：当前实际月龄 {actual_m} 个月，除核对常规免疫规划（乙肝/流脑/麻腮风等）外，满 6 月龄起可按季接种流感疫苗。")
    else:
        parts.append(f"疫苗提示：当前实际出生月龄 {actual_m} 个月，请按实际月龄核对乙肝、脊灰（IPV）、百白破等常规接种安排，接种后 24h 内不沐浴。")

    return " ".join(parts)


def build_baseline_weekly_focus(
    stage: dict[str, Any],
    age_metrics: dict[str, Any],
    risk_category: str,
    risk_level: str,
    profile: dict[str, Any],
    metrics: dict[str, Any],
    signals: list[dict[str, str]],
    stage_info: dict[str, Any],
    upcoming_appointment: dict[str, Any] | None,
) -> dict[str, str]:
    """生成高准确度、个体化数值嵌入的《本周 5 大重点》标准基线。"""
    milk = metrics.get("recommendedDailyMilkMl")
    weight_kg = metrics.get("latestWeightKg")
    gain_week = metrics.get("weightGainGPerWeek")
    feeding_mode_map = {
        "breast_milk": "纯母乳喂养",
        "fortified_breast_milk": "强化母乳喂养",
        "mixed": "混合喂养",
        "formula": "配方奶喂养",
    }
    mode_label = feeding_mode_map.get(str(profile.get("feeding_mode") or profile.get("feedingMode") or ""), "当前喂养方案")

    # 1. 喂养观察
    feed_lines = [f"当前按{stage['ageLabel']}（{stage['name']}，{mode_label}）执行。"]
    if milk and weight_kg:
        feed_lines.append(
            f"按最近体重 {weight_kg:.2f} kg 核算，每日参考总奶量为 {milk['min']}–{milk['max']} mL/天"
            f"（强化期最高不超过安全上限 {milk['safetyCap']} mL/天），建议频次：{milk['frequency']}。"
        )
    elif milk:
        feed_lines.append(f"本阶段每日参考总奶量为 {milk['min']}–{milk['max']} mL/天，频次：{milk['frequency']}。")
    if stage_info.get("stageDeferred") and stage_info.get("stageDeferredReason"):
        feed_lines.append(stage_info["stageDeferredReason"])
    orange_feed_actions = [
        s["action"]
        for s in signals
        if s["code"] in {"low_milk_intake_orange", "prolonged_feeding", "sucking_difficulty", "choking_orange", "vomiting_orange"}
    ]
    if orange_feed_actions:
        feed_lines.extend(orange_feed_actions)
    else:
        feed_lines.append(stage["columns"]["feedingSkills"])

    # 2. 生长监测
    growth_lines = [f"当前采用 {metrics['growthStandard']} 评估，阶段目标：{stage['growthReference']['weightGainTarget']}。"]
    if gain_week is not None:
        growth_lines.append(f"最近一次区间折算周增重约 {gain_week} g/周。")
    else:
        growth_lines.append("目前体重连续点位不足 2 次，建议每周固定晨起排便后空腹用同一台电子秤测量记录。")
    growth_lines.append(stage["columns"]["growthMonitoring"])

    # 3. 家庭照护任务
    top_daily = "、".join(t["title"] for t in stage["dailyTasks"][:4])
    care_lines = [
        f"本周日常必做重点：{top_daily}；睡眠参考 {stage['sleepReference']['totalHours']}（{stage['sleepReference']['note']}）。"
    ]
    if risk_level == "orange":
        care_lines.append("已为您自动插入【连续 3 天喂养与排泄日记】临时打卡任务，请优先记录。")

    # 4. 风险观察
    if risk_level == "red":
        red_titles = "；".join(s["title"] for s in signals if s["level"] == "red")
        risk_text = f"【红色急症警报】已触发：{red_titles}。请立即暂停常规家庭计划并前往医院就诊！"
    elif risk_level == "orange":
        orange_titles = "；".join(s["title"] for s in signals if s["level"] == "orange")
        risk_text = (
            f"【橙色重点关注】当前存在：{orange_titles}。"
            "请在 48 小时内按强化建议调整并复评；若 48 小时无改善或出现拒奶、呼吸 >60 次/分、嗜睡、体温异常等红色信号，立即升级就医。"
        )
    else:
        risk_text = (
            "当前各项指标处于绿色安全范围。日常请持续留意每日 ≥6 片湿尿布、安静呼吸 40–60 次/分、腋温 36.5–37.2℃；"
            "一旦出现拒奶、频繁呛奶、喷射性呕吐、高热或低体温请随时更新近况或立即就医。"
        )

    # 5. 随访建议
    followup_text = _build_followup_and_vaccine_advice(
        age_metrics=age_metrics,
        risk_category=risk_category,
        risk_level=risk_level,
        profile=profile,
        upcoming_appointment=upcoming_appointment,
    )

    return {
        "feedingObservation": " ".join(feed_lines),
        "growthMonitoring": " ".join(growth_lines),
        "homeCareTasks": " ".join(care_lines),
        "riskObservation": risk_text,
        "followUpAdvice": followup_text,
    }


def evaluate_preterm_care_plan(
    baby: dict[str, Any],
    profile: dict[str, Any] | None = None,
    growth_records: list[dict[str, Any]] | None = None,
    checkin: dict[str, Any] | None = None,
    upcoming_appointment: dict[str, Any] | None = None,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """主入口：综合宝宝基础信息、专项护理档案、历史生长记录与近况自查，输出完整确定性护理方案。"""
    templates = load_preterm_templates()
    prof = profile or {}
    chk = checkin or {}

    age_metrics = calculate_age_metrics(baby, reference_date=reference_date)
    risk_category = classify_nutrition_risk(baby, prof, age_metrics)
    stage_info = resolve_stage(age_metrics, capabilities=prof.get("capabilities"))
    stage_code = stage_info["stageCode"]
    stage_tpl = templates["stages"][stage_code]

    metrics = compute_growth_and_milk_metrics(
        stage_code=stage_code,
        age_metrics=age_metrics,
        profile=prof,
        growth_records=growth_records or [],
    )
    signals = detect_risk_signals(
        stage_code=stage_code,
        age_metrics=age_metrics,
        profile=prof,
        metrics=metrics,
        checkin=chk,
    )

    has_red = any(s["level"] == "red" for s in signals)
    has_orange = any(s["level"] == "orange" for s in signals)

    if has_red:
        risk_level = "red"
        pause_routine = True
        review_due_hours = 24
        daily_tasks: list[dict[str, Any]] = []
        weekly_tasks: list[dict[str, Any]] = []
        emergency = {
            **templates["emergencyGuidance"],
            "triggeredRedSignals": [s for s in signals if s["level"] == "red"],
        }
    else:
        pause_routine = False
        emergency = None
        daily_tasks = list(stage_tpl["dailyTasks"])
        weekly_tasks = list(stage_tpl["weeklyTasks"])
        if has_orange:
            risk_level = "orange"
            review_due_hours = 48
            daily_tasks = list(templates["orangeTemporaryTasks"]) + daily_tasks
        else:
            risk_level = "green"
            review_due_hours = None

    weekly_focus = build_baseline_weekly_focus(
        stage=stage_tpl,
        age_metrics=age_metrics,
        risk_category=risk_category,
        risk_level=risk_level,
        profile=prof,
        metrics=metrics,
        signals=signals,
        stage_info=stage_info,
        upcoming_appointment=upcoming_appointment,
    )

    return {
        "templateVersion": templates["version"],
        "age": age_metrics,
        "nutritionRiskCategory": risk_category,
        "stageCode": stage_code,
        "stageName": stage_tpl["name"],
        "stageAgeLabel": stage_tpl["ageLabel"],
        "calendarStageCode": stage_info["calendarStageCode"],
        "stageDeferred": stage_info["stageDeferred"],
        "stageDeferredReason": stage_info["stageDeferredReason"],
        "riskLevel": risk_level,
        "pauseRoutinePlan": pause_routine,
        "reviewDueHours": review_due_hours,
        "triggeredSignals": signals,
        "emergencyGuidance": emergency,
        "metrics": metrics,
        "weeklyFocus": weekly_focus,
        "stageColumns": stage_tpl["columns"],
        "sleepReference": stage_tpl["sleepReference"],
        "dailyTasks": daily_tasks,
        "weeklyTasks": weekly_tasks,
        "aiGenerated": False,
    }
