"""综合风险识别：生长 + 喂养 + 发育 → 正常 / 关注 / 高风险。

对应分工里的「2. AI 风险识别」。单看生长曲线会漏掉一类最危险的情况：**曲线还在
正常区间，但已经在往下掉，且喂养同时出了问题**。这类孩子按单点 Z 分数是「正常」，
却正是需要提前干预的对象。

所以这里做的是「证据融合」而不是单纯的分数排序：

    生长证据（单点 Z、速度、跨线）
        ×  喂养证据（拒奶、呛奶、呕吐、奶量与生长不匹配）
        ×  发育证据（大运动/精细/语言/社交偏离、异常症状）

按照分工文档的定义，最终只输出三档：正常 / 关注 / 高风险，便于护理端直接派单。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

RiskLevel = Literal["normal", "watch", "high"]

RISK_LABEL: dict[str, str] = {"normal": "正常", "watch": "关注", "high": "高风险"}
RISK_COLOR: dict[str, str] = {"normal": "#2E9E5B", "watch": "#E8B23A", "high": "#D94A4A"}


@dataclass
class FeedingContext:
    """喂养侧输入。字段全部可选，缺省即「未采集」，不参与打分。"""

    poor_feeding_days: int = 0      # 连续喂养困难天数
    breast_refusal: bool = False    # 拒奶
    choking: bool = False           # 呛奶
    vomiting: bool = False          # 频繁呕吐
    intake_mismatch: bool = False   # 奶量与生长不匹配
    note: str | None = None

    def score(self) -> tuple[int, list[str]]:
        s = 0
        hits: list[str] = []
        if self.poor_feeding_days >= 3:
            s += 2
            hits.append(f"连续喂养困难 {self.poor_feeding_days} 天")
        elif self.poor_feeding_days > 0:
            s += 1
            hits.append(f"近期喂养困难 {self.poor_feeding_days} 天")
        if self.breast_refusal:
            s += 2
            hits.append("拒奶")
        if self.choking:
            s += 1
            hits.append("呛奶")
        if self.vomiting:
            s += 1
            hits.append("频繁呕吐")
        if self.intake_mismatch:
            s += 1
            hits.append("奶量与生长不匹配")
        return min(s, 6), hits


@dataclass
class DevelopmentContext:
    """发育侧输入。"""

    motor_delay: bool = False
    fine_motor_delay: bool = False
    language_delay: bool = False
    social_delay: bool = False
    abnormal_signs: bool = False    # 呼吸异常、发绀、抽搐、意识异常等
    note: str | None = None

    def score(self) -> tuple[int, list[str]]:
        s = 0
        hits: list[str] = []
        for flag, name in (
            (self.motor_delay, "大运动偏离"),
            (self.fine_motor_delay, "精细运动偏离"),
            (self.language_delay, "语言偏离"),
            (self.social_delay, "社交互动偏离"),
        ):
            if flag:
                s += 2
                hits.append(name)
        if self.abnormal_signs:
            s += 4
            hits.append("存在异常症状（呼吸/发绀/抽搐/意识）")
        return min(s, 8), hits


@dataclass
class RiskResult:
    level: RiskLevel
    score: int
    growth_score: int
    feeding_score: int
    development_score: int
    matched_rule: str
    explanation: str
    evidence: list[str] = field(default_factory=list)
    growth_level: str = "green"

    @property
    def label(self) -> str:
        return RISK_LABEL[self.level]

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "label": self.label,
            "color": RISK_COLOR[self.level],
            "score": self.score,
            "breakdown": {
                "growth": self.growth_score,
                "feeding": self.feeding_score,
                "development": self.development_score,
            },
            "matchedRule": self.matched_rule,
            "explanation": self.explanation,
            "evidence": list(self.evidence),
            "growthAlertLevel": self.growth_level,
        }


_GROWTH_SCORE = {"green": 0, "yellow": 2, "orange": 5, "red": 8}


def assess_risk(
    growth_level: str,
    feeding: FeedingContext | None = None,
    development: DevelopmentContext | None = None,
) -> RiskResult:
    g = _GROWTH_SCORE.get(growth_level, 0)
    f, f_hits = feeding.score() if feeding else (0, [])
    d, d_hits = development.score() if development else (0, [])
    evidence = f_hits + d_hits

    # —— 硬规则优先（可解释、可审计）——
    if growth_level == "red":
        return RiskResult("high", g + f + d, g, f, d, "G1_生长红色预警",
                          "生长指标已达红色预警（Z ≤ -3SD 或大幅跨线下降），按高危儿管理",
                          evidence, growth_level)
    if (development and development.abnormal_signs) and g >= 2:
        return RiskResult("high", g + f + d, g, f, d, "G2_异常症状叠加生长异常",
                          "存在呼吸/发绀/抽搐/意识等异常症状，同时生长已偏离，需立即就医评估",
                          evidence, growth_level)
    if g >= 5 and f >= 3:
        return RiskResult("high", g + f + d, g, f, d, "G3_生长异常伴明确喂养问题",
                          "生长已处橙色预警区间，且喂养端存在明确问题，两者叠加提示摄入不足为主因，"
                          "属于最容易在 2~4 周内滑向重度营养不良的组合",
                          evidence, growth_level)
    if g <= 2 and f >= 4:
        return RiskResult("high", g + f + d, g, f, d, "G4_生长尚可但喂养严重异常",
                          "生长曲线尚在可接受范围，但喂养问题已达严重程度，属于『曲线还没掉、风险已经到』的前置高危",
                          evidence, growth_level)

    if g >= 5 or (g >= 2 and f >= 2) or f >= 4 or d >= 4:
        return RiskResult("watch", g + f + d, g, f, d, "W1_单项或双项异常",
                          "存在单项异常或生长与喂养的轻度叠加，需纳入重点随访并加密监测",
                          evidence, growth_level)
    if g >= 2 or f >= 2 or d >= 2:
        return RiskResult("watch", g + f + d, g, f, d, "W2_轻度偏离",
                          "出现轻度偏离信号，建议 2 周内复测并补充喂养记录",
                          evidence, growth_level)

    return RiskResult("normal", g + f + d, g, f, d, "N0_未见风险信号",
                      "生长、喂养、发育三方面均未见明确风险信号，按常规随访节奏管理",
                      evidence, growth_level)
