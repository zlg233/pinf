"""评估编排：一次调用产出完整的「生长监测 + 分级预警 + 趋势预测 + 综合风险」。

调用链：
    原始记录
      → cleaning      清洗 / 单位归一 / 去重 / 串行校验
      → age + standards 选标准、算横轴、算 Z 分数
      → forecast      未来 4 周趋势
      → alerts        三条链路汇总成 黄/橙/红
      → risk          生长 × 喂养 × 发育 融合成 正常/关注/高风险
      → llm           生成家长与护理端可读的解读（失败自动降级）
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Literal

from . import alerts, cleaning, feeding_context, forecast, llm, risk, standards, validation
from .age import BabyProfile, current_age, record_age, resolve_prematurity, choose_standard
from .rules import LEVEL_LABEL, AlertRules

METRIC_CN = {"weight": "体重", "height": "身长/身高", "head": "头围"}
METRIC_UNIT = {"weight": "kg", "height": "cm", "head": "cm"}
METRICS = ("weight", "height", "head")

# 绘图用的 Z 参考线
CHART_Z_LINES = (-3.0, -2.0, -1.0, 0.0, 1.0, 2.0, 3.0)

# 早产儿矫正月龄的常规使用上限（月）
CORRECTED_AGE_LIMIT_MONTHS = 24.0


def _metric_points(
    cleaned: Iterable[cleaning.CleanRecord],
    baby: BabyProfile,
    metric: str,
    standard: str,
    axis: str,
) -> list[alerts.MetricPoint]:
    """把清洗后的记录投影到标准坐标系，并逐点算 Z。"""
    gender = baby.gender_key
    pts: list[alerts.MetricPoint] = []
    for rec in cleaned:
        if rec.metric != metric:
            continue
        ages = record_age(baby, rec.recorded_at)
        if standard == "fenton":
            x = ages.pma_weeks
        else:
            x = ages.corrected_months if axis == "corrected" else ages.actual_months
        if x is None or x < 0:
            continue

        age_months = ages.corrected_months if axis == "corrected" else ages.actual_months
        point = alerts.MetricPoint(
            metric=metric,
            x=float(x),
            value=rec.value,
            recorded_at=rec.recorded_at,
            age_months=age_months,
            flags=list(rec.flags),
        )

        # WHO 标准只适用于足月儿：早产儿尚未到预产期的记录强行套 WHO 会得出
        # 严重失真的 Z（例如 30 周 1.25kg 对到足月 3.5kg 中位数）。这类点只保留
        # 原始测量值用于计算增速与画点，不参与 Z 分数与单点分级。
        if standard == "who" and axis == "corrected" and ages.corrected_months <= 0.02:
            point.flags.append("before_term")
            point.usable = False
            pts.append(point)
            continue

        # 串行检查标记为「疑似测量误差」的点：照样进图，但不参与判级
        if "non_monotonic" in rec.flags:
            point.usable = False

        try:
            z = standards.z_score(rec.value, standard, metric, gender, point.x)  # type: ignore[arg-type]
            point.z = z.z
            point.percentile = z.percentile
        except standards.OutOfStandardRange:
            # 超出标准覆盖范围（如 WHO 只到 36 月）——保留原始点但不出 Z
            point.flags.append("out_of_standard")
            point.usable = False
        pts.append(point)

    pts.sort(key=lambda p: p.recorded_at)
    return pts


def _chart_curves(standard: str, gender: str, metric: str, x_min: float, x_max: float, steps: int = 24) -> dict:
    """生成标准百分位曲线，供前端直接绘制（避免前端再算一遍）。"""
    if x_max <= x_min:
        x_min, x_max = x_min, x_min + 1
    step = (x_max - x_min) / max(1, steps)
    xs = [x_min + step * i for i in range(steps + 1)]

    lines = {}
    for z in CHART_Z_LINES:
        series = []
        for x in xs:
            try:
                series.append({"x": round(x, 2), "value": round(standards.value_at_z(standard, metric, gender, x, z), 3)})  # type: ignore[arg-type]
            except Exception:
                series.append({"x": round(x, 2), "value": None})
        lines[f"z{z:+.0f}"] = series
    return {"xMin": round(x_min, 2), "xMax": round(x_max, 2), "lines": lines}


def evaluate_baby(
    *,
    birthday: date | datetime,
    gender: str,
    records: Iterable[dict],
    gestational_weeks: float | None = None,
    due_date: date | datetime | None = None,
    feeding: dict | None = None,
    development: dict | None = None,
    feeding_logs: Iterable[dict] | None = None,
    development_assessments: Iterable[dict] | None = None,
    rules: AlertRules | None = None,
    horizon_weeks: int = 4,
    with_narrative: bool = True,
    now: datetime | None = None,
) -> dict:
    rules = rules or AlertRules()
    now = now or datetime.utcnow()
    baby = BabyProfile(birthday=birthday, gender=gender,
                       gestational_weeks=gestational_weeks, due_date=due_date)

    # ---- 1. 清洗 ----
    clean = cleaning.clean_records(records, birthday, now=now)

    # ---- 2. 选标准（带数据自检与自动降级）----
    ages_now = current_age(baby, now)
    is_premature, gw_estimated, birth_weeks = resolve_prematurity(baby)
    standard, standard_note = choose_standard(baby, ages_now.pma_weeks)
    axis = "corrected" if is_premature and ages_now.corrected_months <= CORRECTED_AGE_LIMIT_MONTHS else "actual"

    fallback = None
    if not validation.is_usable(standard):
        broken = [i["message"] for i in validation.validate_cached(standard) if i["severity"] == "error"]
        if standard == "fenton" and validation.is_usable("who"):
            fallback = {
                "from": "fenton",
                "to": "who",
                "reason": "Fenton 曲线数据未通过锚点自检，已自动改用 WHO 标准 + 矫正月龄评估",
                "detail": broken[:5],
            }
            standard = "who"
            axis = "corrected"
            standard_note = "Fenton 数据异常已降级 · WHO + 矫正月龄"

    # ---- 3. 每指标建点 ----
    points_by_metric = {
        m: _metric_points(clean.records, baby, m, standard, axis) for m in METRICS
    }

    # ---- 4. 趋势预测 ----
    x_per_week = 1.0 if standard == "fenton" else 7.0 / 30.44
    forecasts: dict[str, dict] = {}
    for m, pts in points_by_metric.items():
        fc = forecast.forecast_metric(
            [p for p in pts if p.usable], standard, baby.gender_key,
            horizon_weeks=horizon_weeks, x_per_week=x_per_week,
        )
        forecasts[m] = fc.to_dict()

    # ---- 5. 三级预警 ----
    alert = alerts.evaluate(points_by_metric, rules, forecasts, now=now)

    # ---- 6. 综合风险 ----
    # 优先级：人工显式传入 > 由喂养日记/发育评估自动聚合 > 无（不参与打分）
    latest_weight = None
    for p in reversed(points_by_metric.get("weight", [])):
        if p.usable and p.z is not None:
            latest_weight = p.value
            break

    feeding_ctx, feeding_evidence, feeding_source = _resolve_feeding(
        feeding, feeding_logs, now, latest_weight
    )
    dev_ctx, dev_evidence, dev_source = _resolve_development(development, development_assessments, now)

    risk_result = risk.assess_risk(alert.level, feeding_ctx, dev_ctx)
    has_feeding_flag = feeding_ctx is not None and feeding_ctx.score()[0] > 0
    actions = alerts.actions_for(alert, has_feeding_flag=has_feeding_flag)

    # ---- 7. 组装指标快照 ----
    metrics: dict[str, dict] = {}
    for m, pts in points_by_metric.items():
        valid = [p for p in pts if p.z is not None and p.usable]
        fallback_pts = [p for p in pts if p.z is not None]
        latest = valid[-1] if valid else (fallback_pts[-1] if fallback_pts else (pts[-1] if pts else None))
        z_series = [round(p.z, 2) for p in valid]
        metrics[m] = {
            "label": METRIC_CN[m],
            "unit": METRIC_UNIT[m],
            "count": len(pts),
            "latest": None if latest is None else {
                "x": round(latest.x, 2),
                "value": round(latest.value, 2),
                "z": None if latest.z is None else round(latest.z, 2),
                "percentile": None if latest.percentile is None else round(latest.percentile, 1),
                "band": None if latest.z is None else standards.z_band(latest.z)[0],
                "bandColor": None if latest.z is None else standards.z_band(latest.z)[1],
                "recordedAt": latest.recorded_at.strftime("%Y-%m-%d"),
            },
            "series": [
                {
                    "x": round(p.x, 2),
                    "value": round(p.value, 2),
                    "z": None if p.z is None else round(p.z, 2),
                    "date": p.recorded_at.strftime("%Y-%m-%d"),
                    "usable": p.usable,
                    "flags": list(p.flags),
                }
                for p in pts
            ],
            "zSeries": z_series,
            "trend": forecasts[m]["trendLabel"],
        }

    profile = {
        "isPremature": is_premature,
        "gestationalWeeks": None if birth_weeks is None else round(birth_weeks, 1),
        "gestationalWeeksEstimated": gw_estimated,
        "actualMonths": round(ages_now.actual_months, 1),
        "correctedMonths": round(ages_now.corrected_months, 1),
        "pmaWeeks": None if ages_now.pma_weeks is None else round(ages_now.pma_weeks, 1),
    }

    result = {
        "profile": profile,
        "standard": {
            "standard": standard,
            "standardLabel": "Fenton 早产儿标准" if standard == "fenton" else "WHO 儿童生长标准",
            "axis": axis,
            "axisUnit": "week" if standard == "fenton" else "month",
            "axisLabel": "胎龄 PMA（周）" if standard == "fenton" else ("矫正月龄（月）" if axis == "corrected" else "实际月龄（月）"),
            "note": standard_note,
            "fallback": fallback,
            "health": {
                k: {"usable": v["usable"], "issueCount": v["issueCount"]}
                for k, v in validation.summary().items()
                if isinstance(v, dict) and "usable" in v
            },
        },
        "cleaning": clean.to_dict()["stats"],
        "dataIssues": [i.to_dict() for i in clean.issues],
        "metrics": metrics,
        "coverage": _coverage(points_by_metric, standard, baby.gender_key,
                              "week" if standard == "fenton" else "month"),
        "alert": alert.to_dict(),
        "forecast": forecasts,
        "risk": risk_result.to_dict(),
        "context": {
            "feeding": {"source": feeding_source, "evidence": feeding_evidence},
            "development": {"source": dev_source, "evidence": dev_evidence},
        },
        "actions": actions,
        "charts": {
            m: _chart_curves(standard, baby.gender_key, m, *_chart_window(points_by_metric[m]))
            for m in METRICS
            if points_by_metric[m]
        },
        "generatedAt": now.isoformat() + "Z",
        "rulesVersion": "growth-alert/r1",
    }

    if with_narrative:
        result["narrative"] = llm.narrate(llm.build_facts(result))
    return result


def _coverage(points_by_metric, standard: str, gender: str, axis_unit: str) -> dict:
    """把「标准覆盖到哪」说清楚。

    以前 WHO 只到 36 月这件事是隐性的：超范围的点被悄悄剔出分级，接口只给了一个
    `out_of_standard` 标记。护理端看到「正常」并不知道有一半数据根本没参与判定。
    这里把它变成结构化的状态，前端可以直接提示「本指标有 N 条超出覆盖范围」。
    """
    unit_cn = "周" if axis_unit == "week" else "月"
    ranges = {}
    for metric in METRICS:
        lo, hi = standards.standard_range(standard, metric, gender)  # type: ignore[arg-type]
        ranges[metric] = {
            "label": METRIC_CN[metric],
            "min": lo,
            "max": hi,
            "unit": unit_cn,
            "rangeText": f"{lo:g}~{hi:g} {unit_cn}",
        }

    by_metric = {}
    warnings = []
    for metric, pts in points_by_metric.items():
        out = [p for p in pts if "out_of_standard" in p.flags]
        covered = len(pts) - len(out)
        by_metric[metric] = {
            "total": len(pts),
            "covered": covered,
            "outOfCoverage": len(out),
            "outOfCoverageDates": [p.recorded_at.strftime("%Y-%m-%d") for p in out][:10],
        }
        if out:
            warnings.append(
                f"{METRIC_CN[metric]}有 {len(out)} 条记录超出标准覆盖范围"
                f"（{ranges[metric]['rangeText']}），未参与 Z 分数与分级判定"
            )

    return {
        "standard": standard,
        "axisUnit": axis_unit,
        "ranges": ranges,
        "byMetric": by_metric,
        "warnings": warnings,
        "partial": bool(warnings),
    }


def _resolve_feeding(explicit, logs, now, latest_weight):
    """返回 (上下文, 证据, 来源)。人工传参优先，其次自动聚合，都没有则不参与打分。"""
    if explicit:
        fields = risk.FeedingContext.__dataclass_fields__
        return risk.FeedingContext(**{k: v for k, v in explicit.items() if k in fields}), {}, "manual"

    if logs:
        ctx, evidence = feeding_context.build_feeding_context(
            logs, reference_date=now.date(), latest_weight_kg=latest_weight
        )
        if ctx is not None:
            return ctx, evidence, "auto"
        return None, evidence or {}, "none"

    return None, {}, "none"


def _resolve_development(explicit, assessments, now):
    if explicit:
        fields = risk.DevelopmentContext.__dataclass_fields__
        return risk.DevelopmentContext(**{k: v for k, v in explicit.items() if k in fields}), {}, "manual"

    if assessments:
        ctx, evidence = feeding_context.build_development_context(
            assessments, reference_date=now.date()
        )
        if ctx is not None:
            return ctx, evidence, "auto"
        return None, evidence or {}, "none"

    return None, {}, "none"


def _chart_window(points: list[alerts.MetricPoint]) -> tuple[float, float]:
    if not points:
        return 0.0, 1.0
    lo = min(p.x for p in points)
    hi = max(p.x for p in points)
    pad = max(2.0, (hi - lo) * 0.25)
    return max(0.0, lo - pad), hi + pad
