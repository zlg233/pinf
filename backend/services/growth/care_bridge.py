"""生长预警 与 个性化照护计划 的风险等级打通层。

背景：`utils/care_plan_engine.py`（照护计划，张澜格那条线）自己实现了一套
`risk_level`（green / orange / red），判定重点是**近况自查**——体温、呼吸、
精神反应、当日奶量。而 `services/growth/alerts.py` 判的是**纵向生长**——
Z 分数、生长速度、跨百分位带。两套逻辑各有侧重，都实现对了一半，但对外都叫
「风险等级」，就会出现同一个孩子在生长页显示橙、在照护计划页显示绿的情况。

这一层做三件事，**不改动对方任何代码**（零回归风险）：

1. **等级合并**：取两边较严重者作为对外唯一等级，并保留双方原始等级与出处，
   分歧时给出人类可读的原因说明。
2. **色卡对齐**：对外只暴露一套颜色与文案，前端不用再各写一份。
3. **数据回流**：把喂养日记折算成 care_plan 的 checkin 字段（当日奶量、拒奶次数、
   奶量跌幅），让照护计划的奶量规则也能吃到我们这边的真实记录。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Sequence

# 对外统一的四级色卡（照护计划侧没有 yellow，合并时按 green 处理并标注）
LEVEL_RANK: dict[str, int] = {"green": 0, "yellow": 1, "orange": 2, "red": 3}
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
    "red": "#D0453F",
}

SOURCE_LABEL = {
    "growth": "生长监测（Z 分数 / 生长速度 / 跨百分位带）",
    "carePlan": "个性化照护（体温 / 呼吸 / 精神 / 当日奶量）",
}


def _rank(level: str | None) -> int:
    return LEVEL_RANK.get((level or "").strip().lower(), 0)


def merge_levels(growth_level: str | None, care_plan_level: str | None) -> dict:
    """合并两侧风险等级。

    返回体不包含任何业务判断，只做「取高 + 解释差异」，便于前端直接渲染。
    """
    g = (growth_level or "").strip().lower() or None
    c = (care_plan_level or "").strip().lower() or None
    if g not in LEVEL_RANK:
        g = None
    if c not in LEVEL_RANK:
        c = None

    merged = g if _rank(g) >= _rank(c) else c
    merged = merged or "green"

    diverged = bool(g and c and g != c)
    reason = None
    if diverged:
        if _rank(g) > _rank(c):
            (higher_src, higher_lv), (lower_src, lower_lv) = ("growth", g), ("carePlan", c)
        else:
            (higher_src, higher_lv), (lower_src, lower_lv) = ("carePlan", c), ("growth", g)
        reason = (
            f"{SOURCE_LABEL[higher_src]} 判为{LEVEL_LABEL[higher_lv]}，"
            f"而{SOURCE_LABEL[lower_src]} 判为{LEVEL_LABEL[lower_lv]}；"
            f"按较严重者对外呈现，另一侧信号仍需跟进"
        )

    return {
        "level": merged,
        "levelLabel": LEVEL_LABEL[merged],
        "color": LEVEL_COLOR[merged],
        "sources": {"growth": g, "carePlan": c},
        "diverged": diverged,
        "reason": reason,
        # 照护计划侧只做三档，黄色会被它视为正常，提示前端不要把两者画成同一件事
        "carePlanSupportsYellow": False,
    }


def to_care_plan_checkin(
    logs: Iterable[dict],
    *,
    reference_date: date | None = None,
) -> dict:
    """把喂养日记折算成 care_plan 的 checkin 字段。

    只输出 care_plan 规则真正会读的三个键：当日奶量、近 3 天拒奶次数、奶量跌幅。
    数据不足以计算时**不输出该键**（而不是填 0），避免把「没记录」误判成「没吃」。
    """
    items = []
    for log in logs or []:
        if not log:
            continue
        d = log.get("recordDate") or log.get("record_date")
        try:
            day = date.fromisoformat(str(d)[:10])
        except (ValueError, TypeError):
            continue
        items.append((day, log))
    if not items:
        return {}
    items.sort(key=lambda x: x[0])
    ref = reference_date or items[-1][0]

    by_day = {d: l for d, l in items}

    def volume_of(day: date) -> float | None:
        log = by_day.get(day)
        if not log:
            return None
        v = log.get("totalVolumeMl", log.get("total_volume_ml"))
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    out: dict = {}

    today_volume = volume_of(ref)
    if today_volume is not None:
        out["daily_milk_ml"] = round(today_volume, 1)

    refused = 0
    for i in range(3):
        log = by_day.get(ref - timedelta(days=i))
        if log and bool(log.get("refusal")):
            refused += 1
    if by_day:
        out["refused_meals_count"] = refused

    recent = [v for v in (volume_of(ref - timedelta(days=i)) for i in range(3)) if v]
    base = [v for v in (volume_of(ref - timedelta(days=7 - i)) for i in range(4)) if v]
    if recent and base:
        recent_avg = sum(recent) / len(recent)
        base_avg = sum(base) / len(base)
        if base_avg > 0:
            out["milk_drop_percent"] = round(max(0.0, (base_avg - recent_avg) / base_avg * 100), 1)

    return out


def build_unified_view(growth_result: dict, care_plan_result: dict | None) -> dict:
    """从两侧评估结果拼出对外统一视图。任一为 None 时降级为单侧。"""
    growth_level = (growth_result or {}).get("alert", {}).get("level")
    care_level = None
    if care_plan_result:
        care_level = care_plan_result.get("riskLevel") or care_plan_result.get("risk_level")

    merged = merge_levels(growth_level, care_level)
    merged["growthReasons"] = [
        {"title": r.get("title"), "level": r.get("level")}
        for r in (growth_result or {}).get("alert", {}).get("reasons", [])
    ][:5]
    merged["carePlanSignals"] = [
        {"title": s.get("title"), "level": s.get("level")}
        for s in (care_plan_result or {}).get("signals", [])
    ][:5]
    return merged
