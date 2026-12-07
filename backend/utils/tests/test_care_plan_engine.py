"""TDD 单元测试：早产儿个性化护理计划医学规则引擎。

覆盖《早产儿家庭护理与个性化护理计划整合表》核心医学不变量：
1. 矫正月龄、矫正胎龄与营养风险等级判定（3.4 / 5.1 / 8.1）
2. S1~S4 阶段划分与 8.6「能力未达标延后切换」冲突规则
3. 各阶段每日参考奶量计算与 200 mL/(kg·d) 安全硬上限（5.2）
4. 体重增长速率与生长偏离识别（6.2 / 6.4 / 6.5 / 7.2）
5. 绿 / 橙 / 红三级风险判定：红色 100% 熔断暂停常规计划，橙色插入 3 天喂养日记与 48h 复评（3.3 / 7.1~7.4）
6. 用户典型场景：矫正月龄 3 个月 + 近期体重增长较慢 + 喂养困难 → 自动输出本周 5 大重点与阶段任务
"""

from datetime import date

import pytest

from utils.care_plan_engine import evaluate_preterm_care_plan, load_preterm_templates


def test_templates_contain_all_four_stages_and_checklists():
    templates = load_preterm_templates()
    assert set(templates["stages"].keys()) == {"S1", "S2", "S3", "S4"}
    for code in ("S1", "S2", "S3", "S4"):
        stage = templates["stages"][code]
        # 8.1 六个固定栏位
        for field in (
            "feedingGoal",
            "milkVolumeAndFrequency",
            "milkTypeAndFortification",
            "feedingSkills",
            "growthMonitoring",
            "riskSelfCheckAndAiRule",
        ):
            assert stage["columns"].get(field), f"{code} 缺少固定栏位 {field}"
        assert len(stage["dailyTasks"]) >= 7
        assert len(stage["weeklyTasks"]) >= 5


def test_corrected_age_and_s1_green_baseline():
    """出生 32 周早产儿，实际出生 2.5 个月（矫正约 0.5 个月）→ S1 出院过渡期，绿色常规计划。"""
    result = evaluate_preterm_care_plan(
        baby={
            "name": "安安",
            "gender": "女",
            "birthday": date(2026, 9, 22),
            "gestational_weeks": 32,
        },
        profile={
            "birth_weight_g": 1650,
            "discharge_date": date(2026, 10, 25),
            "feeding_mode": "fortified_breast_milk",
            "fortification_plan": "hmf_full",
        },
        growth_records=[
            {"metric": "weight", "value": 2.6, "unit": "kg", "recorded_at": date(2026, 11, 23)},
            {"metric": "weight", "value": 3.0, "unit": "kg", "recorded_at": date(2026, 12, 7)},
        ],
        checkin={
            "wet_diapers_per_day": 7,
            "feeding_duration_minutes": 22,
        },
        reference_date=date(2026, 12, 7),
    )

    assert result["stageCode"] == "S1"
    assert result["riskLevel"] == "green"
    assert result["pauseRoutinePlan"] is False
    # 出生 <34 周 / <2000g 自动归为中危
    assert result["nutritionRiskCategory"] == "medium"
    # 3.0 kg 处于强化喂养期：常规 450~540 mL/d，强化安全上限 600 mL/d
    milk = result["metrics"]["recommendedDailyMilkMl"]
    assert milk["min"] == 450
    assert milk["max"] == 540
    assert milk["fortifiedMax"] == 600
    assert milk["safetyCap"] == 600
    # 包含 S1-D01..S1-D10 和 S1-W01..S1-W06
    daily_ids = [t["id"] for t in result["dailyTasks"]]
    weekly_ids = [t["id"] for t in result["weeklyTasks"]]
    assert "S1-D01" in daily_ids and "S1-D10" in daily_ids
    assert "S1-W01" in weekly_ids and "S1-W06" in weekly_ids


def test_stage_transition_deferred_when_capability_not_met():
    """8.6 冲突规则：矫正月龄已满 3 个月（本应进 S2），但尚不能稳定单次 100mL 间隔 3h → 维持 S1 并提示延后 2 周复评。"""
    result = evaluate_preterm_care_plan(
        baby={
            "name": "乐乐",
            "gender": "男",
            "birthday": date(2026, 7, 20),
            "gestational_weeks": 34,  # 早产 6 周，到 12-07 实际约 4.5 月，矫正约 3 月+
        },
        profile={
            "birth_weight_g": 2100,
            "capabilities": {"can_feed_100ml_3h": False},
        },
        growth_records=[
            {"metric": "weight", "value": 5.2, "unit": "kg", "recorded_at": date(2026, 12, 7)},
        ],
        checkin={},
        reference_date=date(2026, 12, 7),
    )

    assert result["calendarStageCode"] == "S2"
    assert result["stageCode"] == "S1"
    assert result["stageDeferred"] is True
    assert "延后 2 周" in result["stageDeferredReason"]


def test_orange_risk_for_corrected_3m_slow_weight_and_feeding_difficulty():
    """用户核心场景：矫正月龄 3 个月、近期体重增长较慢、喂养困难（单次 >30 分钟 / 吸吮吃吃停停）→ 橙色强化指导。"""
    result = evaluate_preterm_care_plan(
        baby={
            "name": "芽芽",
            "gender": "女",
            "birthday": date(2026, 7, 15),
            "gestational_weeks": 33,
        },
        profile={
            "birth_weight_g": 1850,
            "feeding_mode": "mixed",
            "fortification_plan": "hmf_half",
            "capabilities": {"can_feed_100ml_3h": True},
        },
        growth_records=[
            # 14 天仅增重 120g（60g/周，明显低于 S2 参考 113g/周 与橙色线 100g/周）
            {"metric": "weight", "value": 5.00, "unit": "kg", "recorded_at": date(2026, 11, 23)},
            {"metric": "weight", "value": 5.12, "unit": "kg", "recorded_at": date(2026, 12, 7)},
        ],
        checkin={
            "feeding_duration_minutes": 36,
            "sucking_issue": "weak_or_intermittent",
            "wet_diapers_per_day": 6,
        },
        reference_date=date(2026, 12, 7),
    )

    assert result["stageCode"] == "S2"
    assert result["riskLevel"] == "orange"
    assert result["pauseRoutinePlan"] is False
    assert result["reviewDueHours"] == 48

    signal_codes = {s["code"] for s in result["triggeredSignals"]}
    assert "slow_weight_gain" in signal_codes
    assert "prolonged_feeding" in signal_codes
    assert "sucking_difficulty" in signal_codes

    # 橙色自动加塞「3 天喂养日记」临时任务
    daily_ids = [t["id"] for t in result["dailyTasks"]]
    assert "ORANGE-FEED-DIARY" in daily_ids

    # 本周 5 大重点齐全（喂养观察、生长监测、家庭照护任务、风险观察、随访建议）
    focus = result["weeklyFocus"]
    for key in (
        "feedingObservation",
        "growthMonitoring",
        "homeCareTasks",
        "riskObservation",
        "followUpAdvice",
    ):
        assert focus.get(key), f"本周重点缺少 {key}"


def test_red_signal_immediately_pauses_routine_plan():
    """安全红线：出现任一红色信号（如体温 38.0℃ 或 连续 2 餐拒奶 或 体重下降）→ 立即熔断常规计划并输出急诊指引。"""
    result = evaluate_preterm_care_plan(
        baby={
            "name": "小星",
            "gender": "男",
            "birthday": date(2026, 10, 15),
            "gestational_weeks": 31,
        },
        profile={"birth_weight_g": 1400},
        growth_records=[
            {"metric": "weight", "value": 2.50, "unit": "kg", "recorded_at": date(2026, 11, 30)},
            {"metric": "weight", "value": 2.45, "unit": "kg", "recorded_at": date(2026, 12, 7)},
        ],
        checkin={
            "temperature_c": 38.0,
            "refused_meals_count": 2,
        },
        reference_date=date(2026, 12, 7),
    )

    assert result["riskLevel"] == "red"
    assert result["pauseRoutinePlan"] is True
    assert result["dailyTasks"] == []
    assert result["weeklyTasks"] == []
    assert result["emergencyGuidance"] is not None
    assert "立即就医" in result["emergencyGuidance"]["headline"]
    red_codes = {s["code"] for s in result["triggeredSignals"] if s["level"] == "red"}
    assert {"abnormal_temperature_red", "milk_refusal_red", "weight_stagnant_or_loss"} <= red_codes


def test_high_risk_classification_for_extreme_preterm_and_first_followup():
    """3.4 规则：<28 周或 <1000g 或 BPD 自动判定高危；出院未满 14 天且无随访记录时强烈提示出院 2 周内首次随访。"""
    result = evaluate_preterm_care_plan(
        baby={
            "name": "小芽",
            "gender": "女",
            "birthday": date(2026, 9, 15),
            "gestational_weeks": 27,
        },
        profile={
            "birth_weight_g": 950,
            "discharge_date": date(2026, 12, 1),
            "complications": ["bpd"],
        },
        growth_records=[
            {"metric": "weight", "value": 2.20, "unit": "kg", "recorded_at": date(2026, 12, 7)},
        ],
        checkin={},
        reference_date=date(2026, 12, 7),
    )

    assert result["nutritionRiskCategory"] == "high"
    assert "2 周内" in result["weeklyFocus"]["followUpAdvice"]
