"""生长标准数据自检。

起因：仓库内置的 Fenton LMS 参数在核查时被发现有量级问题——把「40 周、3.5 kg、
50 cm、头围 35 cm」这个标准足月男婴代进去，算出来的 Z 分数是 +7.48（第 100 百分位）。
真实 Fenton 曲线在 40 周、男、50th 的位置应当就是 3.5 kg 上下。

这不是算法错，是**数据错**。但错的数据会直接变成临床上离谱的「显著偏高」警报，
比不给结果更危险。所以这里做两件事：

1. **锚点自检**：用几条公认的参考值（40 周足月儿、WHO 6 月龄中位数）反查 LMS 表，
   偏离超过容差即判定该套标准「不可用」。
2. **自动降级**：评估时若首选标准未通过自检，自动切到通过自检的标准（早产儿改走
   WHO + 矫正月龄，这是临床上通行的替代方案），并把降级原因写进返回结果。

等团队按 Fenton 2013 原表修好数据后，自检通过就会自动切回 Fenton，不需要改代码。
"""

from __future__ import annotations

from dataclasses import dataclass

from .standards import LMS_TABLE, OVERRIDE_META

Severity = str  # "error" | "warning"


@dataclass(frozen=True)
class Check:
    standard: str
    metric: str
    x: float
    expected: float
    tol: float
    label: str


# 锚点：横轴位置 → 中位数期望值（容差内即通过）
# Fenton 单位：体重 g，身长/头围 cm；横轴为胎龄周
FENTON_ANCHORS: tuple[Check, ...] = (
    Check("fenton", "weight", 30, 1400, 250, "30 周男婴体重 50th"),
    Check("fenton", "weight", 40, 3500, 400, "40 周男婴体重 50th"),
    Check("fenton", "height", 40, 50.5, 2.5, "40 周男婴身长 50th"),
    Check("fenton", "head", 40, 35.0, 2.0, "40 周男婴头围 50th"),
)

# WHO / CDC 婴儿表，横轴为月龄
WHO_ANCHORS: tuple[Check, ...] = (
    Check("who", "weight", 0, 3.4, 0.6, "出生体重 50th"),
    Check("who", "weight", 6, 7.9, 0.9, "6 月龄体重 50th"),
    Check("who", "weight", 12, 9.8, 1.2, "12 月龄体重 50th"),
    Check("who", "height", 12, 75.5, 3.0, "12 月龄身长 50th"),
    Check("who", "head", 12, 46.0, 2.5, "12 月龄头围 50th"),
)

ANCHORS = {"fenton": FENTON_ANCHORS, "who": WHO_ANCHORS}


def _lms_at(standard: str, metric: str, x: float) -> tuple[float, float, float] | None:
    rows = LMS_TABLE.get((standard, metric, "male"))
    if not rows:
        return None
    for i in range(len(rows) - 1):
        x0, L0, M0, S0 = rows[i]
        x1, L1, M1, S1 = rows[i + 1]
        if x0 <= x <= x1:
            r = (x - x0) / (x1 - x0) if x1 != x0 else 0.0
            return L0 + (L1 - L0) * r, M0 + (M1 - M0) * r, S0 + (S1 - S0) * r
    x0, L0, M0, S0 = min(rows, key=lambda row: abs(row[0] - x))
    return L0, M0, S0


def validate_standard(standard: str) -> list[dict]:
    """返回该套标准的问题清单，空列表代表通过。"""
    issues: list[dict] = []
    for check in ANCHORS.get(standard, ()):
        lms = _lms_at(check.standard, check.metric, check.x)
        if lms is None:
            issues.append({"code": "MISSING_TABLE", "severity": "error",
                           "message": f"缺少 {standard} / {check.metric} 的 LMS 表"})
            continue
        _, M, S = lms
        if S <= 0 or S > 0.6:
            issues.append({"code": "INVALID_S", "severity": "error",
                           "message": f"{check.label} 的 S={S:g} 不合理（应在 0~0.6）"})
        if abs(M - check.expected) > check.tol:
            issues.append({
                "code": "ANCHOR_MISMATCH",
                "severity": "error",
                "message": (
                    f"{check.label} 在 LMS 表中为 {M:.1f}，公认参考值约 {check.expected:g}"
                    f"（容差 ±{check.tol:g}），偏差 {M - check.expected:+.1f}"
                ),
                "metric": check.metric,
                "x": check.x,
                "actual": round(M, 2),
                "expected": check.expected,
            })

    # 单调性：中位数必须随横轴递增
    for metric in ("weight", "height", "head"):
        rows = LMS_TABLE.get((standard, metric, "male"))
        if not rows:
            continue
        for (x0, _, m0, _), (x1, _, m1, _) in zip(rows, rows[1:]):
            if m1 <= m0:
                issues.append({
                    "code": "NON_MONOTONIC",
                    "severity": "warning",
                    "message": f"{standard}/{metric} 中位数在 {x0:g}→{x1:g} 之间未递增（{m0:.2f}→{m1:.2f}）",
                    "metric": metric,
                })
                break
    return issues


_validation_cache: dict[str, list[dict]] = {}


def validate_cached(standard: str) -> list[dict]:
    if standard not in _validation_cache:
        _validation_cache[standard] = validate_standard(standard)
    return _validation_cache[standard]


def is_usable(standard: str) -> bool:
    return not any(i["severity"] == "error" for i in validate_cached(standard))


def summary() -> dict:
    out = {}
    for std in ("who", "fenton"):
        issues = validate_cached(std)
        out[std] = {
            "usable": not any(i["severity"] == "error" for i in issues),
            "issueCount": len(issues),
            "issues": issues,
        }
    if OVERRIDE_META:
        out["override"] = dict(OVERRIDE_META)
    return out
