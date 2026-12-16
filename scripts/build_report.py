"""生成汇报用的可视化 HTML（自包含，双击即可打开）。

不依赖 matplotlib：图表用 SVG 直接画，保证任何机器上都能打开、也能直接
截图贴进汇报文档。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from demo_growth_alert import CASES, BIRTH, DUE, GW, NOW  # noqa: E402
from services.growth import evaluate_baby, standards  # noqa: E402

OUT = ROOT / "docs" / "reports" / "growth-alert-report.html"

LEVEL_STYLE = {
    "green": ("#2E9E5B", "正常"),
    "yellow": ("#D9A31B", "黄色预警"),
    "orange": ("#DE7A2B", "橙色预警"),
    "red": ("#D0453F", "红色预警"),
}

W, H = 400, 290
ML, MR, MT, MB = 46, 18, 26, 34


def svg_chart(metric: str, raw_series: list[dict], forecast: dict, title: str, unit: str,
              x0: float = 0.0, x1: float = 6.0) -> str:
    """画一张「标准百分位带 + 实测点 + 预测区间」的图。

    未达预产期的记录（before_term）横轴无法落在矫正月龄上，不画进图里，
    只在标题上标注条数，避免出现「1.25kg 挤在 0 月龄」的误解。
    """
    gender = "male"
    skipped = [p for p in raw_series if "before_term" in p.get("flags", [])]
    series = [p for p in raw_series if "before_term" not in p.get("flags", [])]
    if skipped:
        title += f"（另有 {len(skipped)} 条未达预产期的记录未纳入）"
    # y 轴范围取标准曲线与实测点的并集
    ys = []
    for z in (-2.0, 0.0, 2.0):
        for i in range(25):
            x = x0 + (x1 - x0) * i / 24
            ys.append(standards.value_at_z("who", metric, gender, x, z))
    ys += [p["value"] for p in series]
    ys += [p["valueLow"] for p in forecast.get("points", [])]
    ys += [p["valueHigh"] for p in forecast.get("points", [])]
    lo, hi = min(ys), max(ys)
    pad = (hi - lo) * 0.08 or 0.5
    lo, hi = lo - pad, hi + pad

    def X(v):
        return ML + (v - x0) / (x1 - x0) * (W - ML - MR)

    def Y(v):
        return MT + (1 - (v - lo) / (hi - lo)) * (H - MT - MB)

    def path(pts):
        return " ".join(f"{'M' if i == 0 else 'L'}{X(x):.1f},{Y(v):.1f}" for i, (x, v) in enumerate(pts))

    parts = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img">']

    # 网格与坐标轴
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        parts.append(f'<line x1="{ML}" y1="{Y(v):.1f}" x2="{W - MR}" y2="{Y(v):.1f}" stroke="#EEF0F2"/>')
        parts.append(f'<text x="{ML - 8}" y="{Y(v) + 4:.1f}" class="ax" text-anchor="end">{v:.1f}</text>')
    for i in range(int(x1 - x0) + 1):
        x = x0 + i
        parts.append(f'<line x1="{X(x):.1f}" y1="{MT}" x2="{X(x):.1f}" y2="{H - MB}" stroke="#F3F4F6"/>')
        parts.append(f'<text x="{X(x):.1f}" y="{H - MB + 16}" class="ax" text-anchor="middle">{x:g}</text>')

    # 标准带
    band_pts = [(x0 + (x1 - x0) * i / 24, standards.value_at_z("who", metric, gender,
                x0 + (x1 - x0) * i / 24, 2.0)) for i in range(25)]
    band_back = [(x, standards.value_at_z("who", metric, gender, x, -2.0)) for x, _ in reversed(band_pts)]
    parts.append('<path d="' + path(band_pts) + " " + " ".join(
        f"L{X(x):.1f},{Y(v):.1f}" for x, v in band_back) + 'Z" fill="#2E9E5B" opacity="0.07"/>')
    for z, color, dash in ((0.0, "#8A9299", ""), (-2.0, "#DE7A2B", "5 4"), (2.0, "#DE7A2B", "5 4")):
        pts = [(x0 + (x1 - x0) * i / 24, standards.value_at_z("who", metric, gender,
                x0 + (x1 - x0) * i / 24, z)) for i in range(25)]
        parts.append(f'<path d="{path(pts)}" fill="none" stroke="{color}" stroke-width="1.4"'
                     + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")

    # 实测折线
    pts = [(p["x"], p["value"]) for p in series if p["usable"]]
    if len(pts) > 1:
        parts.append(f'<path d="{path(pts)}" fill="none" stroke="#2D6CDF" stroke-width="2"/>')

    # 预测
    fpts = [(p["x"], p["value"]) for p in forecast.get("points", [])]
    if fpts and series:
        anchor = [(series[-1]["x"], series[-1]["value"])] + fpts
        parts.append(f'<path d="{path(anchor)}" fill="none" stroke="#7A5AF8" stroke-width="1.8" stroke-dasharray="6 4"/>')
        hi_pts = [(p["x"], p["valueHigh"]) for p in forecast["points"]]
        lo_pts = list(reversed([(p["x"], p["valueLow"]) for p in forecast["points"]]))
        parts.append('<path d="' + path(hi_pts) + " " + " ".join(
            f"L{X(x):.1f},{Y(v):.1f}" for x, v in lo_pts) + 'Z" fill="#7A5AF8" opacity="0.10"/>')

    # 实测点（按 Z 分色，疑似误差点画空心）
    for p in series:
        if p["z"] is None:
            color, fill = "#B9BEC4", "#FFFFFF"
        else:
            color = standards.z_band(p["z"])[1]
            color = {"green": "#2E9E5B", "yellow": "#D9A31B", "orange": "#DE7A2B", "red": "#D0453F"}[color]
            fill = color if p["usable"] else "#FFFFFF"
        parts.append(f'<circle cx="{X(p["x"]):.1f}" cy="{Y(p["value"]):.1f}" r="4" '
                     f'fill="{fill}" stroke="{color}" stroke-width="1.6"><title>{p["date"]}  '
                     f'{p["value"]} {unit}  '
                     + ("Z=" + format(p["z"], "+.2f") if p["z"] is not None else "未纳入标准评估")
                     + '</title></circle>')

    parts.append(f'<text x="{ML}" y="15" class="ttl">{title}</text>')
    parts.append(f'<text x="{W - MR}" y="{H - 4}" class="ax" text-anchor="end">矫正月龄（月）</text>')
    parts.append("</svg>")
    return "".join(parts)


def case_block(case: dict, r: dict) -> str:
    color, label = LEVEL_STYLE[r["alert"]["level"]]
    risk = r["risk"]
    rows = "".join(
        f"<tr><td>{d['label']}</td><td class='num'>{d['latest']['value']:.2f} {d['unit']}</td>"
        f"<td class='num'>{d['latest']['z']:+.2f}</td>"
        f"<td class='num'>{d['latest']['percentile']:.1f}</td>"
        f"<td><span class='tag' style='background:{LEVEL_STYLE[{'green':'green','yellow':'yellow','orange':'orange','red':'red'}.get(standards.z_band(d['latest']['z'])[1],'green')][0]}1A;color:{LEVEL_STYLE[{'green':'green','yellow':'yellow','orange':'orange','red':'red'}.get(standards.z_band(d['latest']['z'])[1],'green')][0]}'>"
        f"{d['latest']['band']}</span></td><td>{d['trend']}</td></tr>"
        for d in r["metrics"].values() if d["latest"]
    )
    reasons = "".join(
        f"<li><span class='lv' style='color:{LEVEL_STYLE[x['level']][0]}'>{x['levelLabel']}</span> "
        f"<b>{x['title']}</b><br><span class='dim'>{x['detail']}</span></li>"
        for x in r["alert"]["reasons"]
    ) or "<li class='dim'>未触发任何预警规则</li>"

    charts = ""
    for metric in ("weight", "height"):
        if metric in r["charts"]:
            charts += svg_chart(
                metric, r["metrics"][metric]["series"], r["forecast"][metric],
                f"{r['metrics'][metric]['label']}", r["metrics"][metric]["unit"],
            )

    return f"""
<section class="case">
  <div class="case-head">
    <div>
      <h3>{case['title']}</h3>
      <p class="dim">{case['desc']}</p>
    </div>
    <div class="verdict" style="border-color:{color};color:{color}">
      <span class="v-label">{label}</span>
      <span class="v-sub">综合风险：{risk['label']}</span>
    </div>
  </div>
  <div class="charts">{charts}</div>
  <table class="tbl">
    <thead><tr><th>指标</th><th>最新值</th><th>Z 分数</th><th>百分位</th><th>分级</th><th>趋势</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <div class="two-col">
    <div><h4>触发依据（{len(r['alert']['reasons'])} 条）</h4><ul class="reasons">{reasons}</ul></div>
    <div>
      <h4>预测与建议</h4>
      <p class="fc">{r['forecast']['weight']['verdict']}</p>
      <p class="dim">规则 {risk['matchedRule']} ｜ {risk['explanation']}</p>
      <ul class="acts">{''.join(f"<li>[{a['actor']}] {a['text']}</li>" for a in r['actions'])}</ul>
    </div>
  </div>
</section>"""


def main() -> int:
    results = []
    for case in CASES:
        r = evaluate_baby(
            birthday=BIRTH, gender="男", gestational_weeks=GW, due_date=DUE,
            records=case["records"](), feeding=case["feeding"],
            development=case["development"], with_narrative=False, now=NOW,
        )
        results.append((case, r))

    body = "".join(case_block(c, r) for c, r in results)
    std = results[0][1]["standard"]

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>生长监测与分级预警 · 阶段汇报</title>
<style>
:root{{--ink:#1F2429;--dim:#6B747C;--line:#E7EAED;--bg:#FFFFFF;--soft:#F7F8FA;--accent:#2D6CDF}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--soft);color:var(--ink);font:15px/1.75 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1000px;margin:0 auto;padding:40px 28px 80px}}
header{{padding:36px 32px;background:#fff;border-radius:14px;border:1px solid var(--line);margin-bottom:22px}}
h1{{margin:0 0 6px;font-size:26px;letter-spacing:.5px}}
h2{{font-size:18px;margin:34px 0 14px;padding-left:11px;border-left:3px solid var(--accent)}}
h3{{margin:0 0 4px;font-size:16px}}
h4{{margin:0 0 8px;font-size:13px;color:var(--dim);font-weight:600;letter-spacing:.6px}}
.dim{{color:var(--dim);font-size:13.5px}}
.meta{{display:flex;gap:26px;flex-wrap:wrap;margin-top:14px;font-size:13px;color:var(--dim)}}
.case{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:26px 28px;margin-bottom:18px}}
.case-head{{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;margin-bottom:18px}}
.verdict{{border:1.5px solid;border-radius:10px;padding:10px 18px;text-align:center;min-width:118px}}
.v-label{{display:block;font-size:17px;font-weight:700}}
.v-sub{{display:block;font-size:12px;opacity:.85;margin-top:2px}}
.charts{{display:flex;gap:18px;flex-wrap:wrap;margin:6px 0 18px}}
.chart{{width:calc(50% - 9px);min-width:300px;height:auto;background:#FCFCFD;border-radius:8px;border:1px solid var(--line)}}
.ax{{font-size:9px;fill:#98A0A7}}
.ttl{{font-size:10.5px;fill:#4A5259;font-weight:600}}
.tbl{{width:100%;border-collapse:collapse;font-size:13.5px;margin:4px 0 18px}}
.tbl th{{text-align:left;font-weight:600;color:var(--dim);border-bottom:1px solid var(--line);padding:8px 6px;font-size:12.5px}}
.tbl td{{padding:9px 6px;border-bottom:1px solid #F2F4F6}}
.num{{font-variant-numeric:tabular-nums;font-family:ui-monospace,Consolas,monospace}}
.tag{{display:inline-block;padding:1px 8px;border-radius:20px;font-size:12px}}
.two-col{{display:grid;grid-template-columns:1fr 1fr;gap:26px}}
ul{{margin:0;padding-left:18px}}
li{{margin-bottom:7px;font-size:13.5px}}
.reasons .lv{{font-weight:700;font-size:12px;margin-right:4px}}
.fc{{background:var(--soft);border-radius:8px;padding:10px 13px;font-size:13.5px;margin:0 0 8px}}
.acts{{font-size:13px;color:#3D444B}}
.note{{background:#FFF9EC;border:1px solid #F2DFB4;border-radius:10px;padding:16px 20px;font-size:13.5px}}
.note b{{color:#8A6116}}
.foot{{text-align:center;color:var(--dim);font-size:12px;margin-top:30px}}
@media (max-width:720px){{.two-col{{grid-template-columns:1fr}}.chart{{width:100%}}}}
</style></head><body><div class="wrap">

<header>
  <h1>生长监测与智能预警 · 阶段进展</h1>
  <p class="dim">崔清剑 · 计算机技术（生长监测与智能预警）｜ 早产儿随访系统「早护通」</p>
  <div class="meta">
    <span>标准：{std['standardLabel']} · {std['axisLabel']}</span>
    <span>规则版本：growth-alert/r1</span>
    <span>生成时间：{datetime.now():%Y-%m-%d %H:%M}</span>
  </div>
</header>

<h2>一、分工对照</h2>
<section class="case">
<table class="tbl">
<thead><tr><th style="width:46%">分工要求</th><th>当前状态</th></tr></thead>
<tbody>
<tr><td>① 完善身高、体重、头围数据处理</td><td>已完成：单位归一（g/kg/斤/m/mm）、可信区间拦截、同日重复合并、串行回退标记</td></tr>
<tr><td>② 实现 Z-score 及生长曲线</td><td>已完成：LMS 反解 Z、|Z|&gt;3 分段校正、Z↔百分位双向换算、±3SD 参考曲线</td></tr>
<tr><td>③ 按既定医学规则实现黄/橙/红三级预警</td><td>已完成：单点 Z + 生长速度 + 跨百分位带 + 体重身长失衡 + 预测前置，共 11 类规则</td></tr>
<tr><td>AI 生长趋势预测（未来 4 周）</td><td>已完成：Theil-Sen 稳健趋势 + 阻尼外推，输出未来 4 周 Z 轨迹与区间</td></tr>
<tr><td>AI 风险识别（生长+喂养+发育 → 正常/关注/高风险）</td><td>已完成：三层证据融合，8 条可审计的判定规则</td></tr>
</tbody></table>
</section>

<h2>二、三个典型病例的跑通结果</h2>
{body}

<h2>三、需要团队一起看的两件事</h2>
<section class="case">
<div class="note">
<b>1. 仓库内置的 Fenton 早产儿曲线数据有量级问题。</b><br>
把「40 周、3.5kg、50cm、头围 35cm」这个标准足月男婴代进去，算出的 Z 分数是 <b>+7.48</b>（第 100 百分位）。
真实 Fenton 曲线在这一点应当就是 50 百分位。目前已加锚点自检，检测到异常时<b>自动降级为 WHO + 矫正月龄</b>评估，
不会把错误数据变成临床警报；等按 Fenton 2013 原表修好数据，自检通过后会自动切回。<br><br>
<b>2. WHO 表只覆盖 0~36 月。</b>超过 36 月的记录目前只能保留原始值、不参与 Z 分级，需要补 36~72 月数据或明确产品边界。
</div>
<h4 style="margin-top:22px">对应的下一步</h4>
<ul>
<li>请儿科/护理团队提供 Fenton 2013 原表（或确认改用 WHO 矫正月龄一致性方案）；</li>
<li>请儿科确认三级预警的具体切点（当前用的是 WS/T 423-2022 通行切点，已抽成配置文件，改参数不用改代码）；</li>
<li>与潘莹/吴颖的「AI 风险识别特征清单」对齐喂养、发育字段，把现在留空的入参接上；</li>
<li>与黄北柱的推送模块对接：红色预警走即时推送，橙/黄走随访任务队列。</li>
</ul>
</section>

<div class="foot">早护通 · 生长监测与智能预警模块　|　数据为模拟随访数据，不含真实患者信息</div>
</div></body></html>"""

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"已生成 {OUT}  ({len(html) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
