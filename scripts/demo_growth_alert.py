"""生长监测与分级预警 —— 端到端演示。

三个模拟病例，覆盖三种典型场景：

    A 沿 50 百分位稳步追赶的早产儿      → 期望「正常」
    B 近两个月体重停滞 + 喂养困难        → 期望「橙/红」并触发趋势预测
    C 单位错误 / 重复录入 / 未来日期的脏数据 → 期望清洗后仍能给出结论

运行：
    cd backend && python ../scripts/demo_growth_alert.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from services.growth import evaluate_baby  # noqa: E402
from services.growth import standards  # noqa: E402

OUT_DIR = ROOT / "docs" / "reports"
BIRTH = datetime(2026, 5, 1)
GW = 30.0            # 出生孕周
DUE = BIRTH + timedelta(days=int((40 - GW) * 7))   # 预产期 ≈ 2026-07-10
NOW = datetime(2026, 12, 1)


def corrected_months(t: datetime) -> float:
    return max(0.0, (t - DUE).days / 30.44)


def actual_months(t: datetime) -> float:
    return max(0.0, (t - BIRTH).days / 30.44)


def median_value(metric: str, t: datetime, gender: str = "male") -> float:
    """取 WHO 中位数（用实际月龄查表，仅用于生成合理的模拟轨迹）。"""
    m = actual_months(t)
    return standards.value_at_z("who", metric, gender, min(m, 36.0), 0.0)


# ---------------------------------------------------------------------------
# 病例 A：稳步追赶
# ---------------------------------------------------------------------------

def case_a_records() -> list[dict]:
    """出生 30 周、1.25kg；到预产期时仍偏小，之后沿 WHO 同龄中位数稳步追赶。"""
    plan = [
        (datetime(2026, 5, 1), 1.25, 38.0, 27.0),
        (datetime(2026, 5, 20), 1.62, 40.6, 28.5),
        (datetime(2026, 6, 10), 2.30, 43.8, 30.8),
        (datetime(2026, 7, 5), 3.45, 47.6, 33.4),
        (datetime(2026, 8, 3), 4.00, 53.8, 36.7),
        (datetime(2026, 9, 2), 4.70, 57.7, 38.7),
        (datetime(2026, 10, 3), 5.52, 60.9, 40.2),
        (datetime(2026, 11, 2), 6.24, 63.4, 41.3),
        (datetime(2026, 11, 28), 6.82, 65.1, 42.1),
    ]
    out = []
    for t, w, h, hc in plan:
        out += [
            {"id": len(out) + 1, "metric": "weight", "value": w, "unit": "kg", "recordedAt": t.isoformat()},
            {"id": len(out) + 2, "metric": "height", "value": h, "unit": "cm", "recordedAt": t.isoformat()},
            {"id": len(out) + 3, "metric": "head", "value": hc, "unit": "cm", "recordedAt": t.isoformat()},
        ]
    return out


# ---------------------------------------------------------------------------
# 病例 B：体重停滞 + 喂养困难
# ---------------------------------------------------------------------------

def case_b_records() -> list[dict]:
    """前期追赶尚可，近 2 个月体重几乎不增，曲线连续跨线下滑。"""
    plan = [
        (datetime(2026, 5, 1), 1.15, 37.5, 26.8),
        (datetime(2026, 5, 20), 1.48, 40.0, 28.2),
        (datetime(2026, 6, 10), 2.05, 43.0, 30.4),
        (datetime(2026, 7, 5), 3.05, 46.8, 33.0),
        (datetime(2026, 8, 3), 3.85, 53.4, 36.5),
        (datetime(2026, 9, 2), 4.50, 57.0, 38.2),
        (datetime(2026, 10, 3), 4.85, 59.5, 39.4),
        (datetime(2026, 11, 2), 4.98, 61.0, 40.0),
        (datetime(2026, 11, 28), 5.05, 61.8, 40.3),
    ]
    out = []
    for t, w, h, hc in plan:
        out += [
            {"id": len(out) + 1, "metric": "weight", "value": w, "unit": "kg", "recordedAt": t.isoformat()},
            {"id": len(out) + 2, "metric": "height", "value": h, "unit": "cm", "recordedAt": t.isoformat()},
            {"id": len(out) + 3, "metric": "head", "value": hc, "unit": "cm", "recordedAt": t.isoformat()},
        ]
    return out


# ---------------------------------------------------------------------------
# 病例 C：在 A 的基础上注入脏数据
# ---------------------------------------------------------------------------

def case_c_records() -> list[dict]:
    recs = case_a_records()
    recs = [r for r in recs if not (
        r["metric"] == "head" and r["recordedAt"].startswith("2026-10-03")
    )]
    recs.append({"id": 900, "metric": "weight", "value": 6850, "unit": "kg",
                 "recordedAt": "2026-11-28T09:00:00"})           # 单位填 kg、数值是 g
    recs.append({"id": 901, "metric": "height", "value": 0.606, "unit": "m",
                 "recordedAt": "2026-11-28T09:05:00"})           # 单位填 m、数值是 m
    recs.append({"id": 902, "metric": "weight", "value": 6.88, "unit": "kg",
                 "recordedAt": "2026-11-28T09:10:00"})           # 同日重复录入
    recs.append({"id": 903, "metric": "height", "value": 58.0, "unit": "cm",
                 "recordedAt": "2026-10-20T10:00:00"})           # 身长回退（疑似量错）
    recs.append({"id": 904, "metric": "weight", "value": 7.30, "unit": "kg",
                 "recordedAt": "2026-12-20T10:00:00"})           # 未来日期
    recs.append({"id": 905, "metric": "weight", "value": 61.5, "unit": "cm",
                 "recordedAt": "2026-09-02T10:00:00"})           # 把身长填进体重
    recs.append({"id": 906, "metric": "weight", "value": 0.0, "unit": "kg",
                 "recordedAt": "2026-08-03T10:00:00"})           # 空值
    return recs


# ---------------------------------------------------------------------------
# 运行
# ---------------------------------------------------------------------------

CASES = [
    {
        "key": "A",
        "title": "病例 A：稳步追赶的早产儿",
        "desc": "30 周出生、1.25kg，出院后逐月随访，沿中位数稳步追赶",
        "records": case_a_records,
        "feeding": {"poor_feeding_days": 0},
        "development": {},
    },
    {
        "key": "B",
        "title": "病例 B：体重停滞 + 喂养困难",
        "desc": "近 2 个月体重几乎不增，家长主诉拒奶、每次只吃 30~40ml",
        "records": case_b_records,
        "feeding": {"poor_feeding_days": 18, "breast_refusal": True, "intake_mismatch": True},
        "development": {},
    },
    {
        "key": "C",
        "title": "病例 C：脏数据压力测试",
        "desc": "在 A 的数据上注入单位错误、重复录入、未来日期、指标串行",
        "records": case_c_records,
        "feeding": {"poor_feeding_days": 0},
        "development": {},
    },
]


def run() -> list[dict]:
    results = []
    for case in CASES:
        result = evaluate_baby(
            birthday=BIRTH,
            gender="男",
            gestational_weeks=GW,
            due_date=DUE,
            records=case["records"](),
            feeding=case["feeding"],
            development=case["development"],
            with_narrative=False,   # 演示阶段不耗算力，单独再跑
            now=NOW,
        )
        results.append({"case": case, "result": result})
    return results


def brief(case: dict, r: dict) -> str:
    a = r["alert"]
    risk = r["risk"]
    lines = [
        f"\n{'=' * 78}",
        f"{case['title']}",
        f"{case['desc']}",
        f"{'-' * 78}",
        f"标准：{r['standard']['standardLabel']} · {r['standard']['axisLabel']}",
        f"矫正月龄：{r['profile']['correctedMonths']} 月　实际月龄：{r['profile']['actualMonths']} 月　PMA：{r['profile']['pmaWeeks']} 周",
        f"清洗：原始 {r['cleaning']['rawRecords']} 条 → 保留 {r['cleaning']['keptRecords']} 条，"
        f"剔除 {r['cleaning']['droppedRecords']} 条，问题 {r['cleaning']['issueCount']} 项",
    ]
    if r["standard"].get("fallback"):
        lines.append(f"⚠ 标准降级：{r['standard']['fallback']['reason']}")

    lines.append("")
    for m, d in r["metrics"].items():
        if not d["latest"]:
            continue
        lt = d["latest"]
        z = "  -  " if lt["z"] is None else f"{lt['z']:+.2f}"
        lines.append(
            f"  {d['label']:<8} 最新 {lt['value']:>6.2f}{d['unit']:<3} "
            f"Z={z:<7} 第{(lt['percentile'] or 0):>5.1f}百分位  {lt['band'] or '-':<5} 趋势 {d['trend']}"
        )

    lines.append(f"\n  ▶ 预警等级：{a['levelLabel']}（{a['level']}）")
    for reason in a["reasons"]:
        lines.append(f"     · [{reason['levelLabel']}] {reason['title']} — {reason['detail']}")
    if not a["reasons"]:
        lines.append("     · 未触发任何预警规则")

    lines.append(f"\n  ▶ 综合风险：{risk['label']}（{risk['level']}）· 规则 {risk['matchedRule']}")
    lines.append(f"     {risk['explanation']}")
    if risk["evidence"]:
        lines.append(f"     证据：{'、'.join(risk['evidence'])}")

    for m, fc in r["forecast"].items():
        if fc["trendLabel"] == "数据不足":
            continue
        lines.append(f"  ▶ {fc['metricLabel']}预测：{fc['verdict']}")

    lines.append("\n  ▶ 建议动作：")
    for act in r["actions"]:
        lines.append(f"     · [{act['actor']}/{act['priority']}] {act['text']}")

    if r["dataIssues"]:
        lines.append("\n  ▶ 数据问题：")
        for issue in r["dataIssues"][:8]:
            lines.append(f"     · ({issue['level']}) {issue['message']}")
        if len(r["dataIssues"]) > 8:
            lines.append(f"     · …另有 {len(r['dataIssues']) - 8} 项")
    return "\n".join(lines)


def main() -> int:
    results = run()
    text = "\n".join(brief(c["case"], c["result"]) for c in results)
    print(text)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "cases": [
            {"case": {k: v for k, v in c["case"].items() if k != "records"}, "result": c["result"]}
            for c in results
        ],
    }
    (OUT_DIR / "growth-alert-demo.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n已写出 {OUT_DIR / 'growth-alert-demo.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
