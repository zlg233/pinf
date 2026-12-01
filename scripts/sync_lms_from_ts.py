"""从 app_end/utils/{whoData,fentonData}.ts 抽取 LMS 参数，生成 Python 数据表。

单一数据源原则：前端 TypeScript 是生长标准的唯一事实来源，本脚本负责
把它镜像为后端可直接使用的 Python 常量，避免两份数据手工漂移。

用法：
    python scripts/sync_lms_from_ts.py          # 生成
    python scripts/sync_lms_from_ts.py --check  # 仅校验是否与 TS 一致
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS_DIR = ROOT / "app_end" / "utils"
OUT = ROOT / "backend" / "services" / "growth" / "lms_data.py"

# 匹配：export const whoWeightMale: MetricData = {
SECTION = re.compile(r"export const (who|fenton)(\w+?)(Male|Female)\b[^=]*=\s*\{")
ROW = re.compile(
    r"\{\s*ageMonths:\s*(-?\d+(?:\.\d+)?)\s*,\s*"
    r"L:\s*(-?\d+(?:\.\d+)?)\s*,\s*"
    r"M:\s*(-?\d+(?:\.\d+)?)\s*,\s*"
    r"S:\s*(-?\d+(?:\.\d+)?)\s*\}"
)


def parse_file(path: Path) -> dict[tuple[str, str, str], list[tuple[float, float, float, float]]]:
    text = path.read_text(encoding="utf-8")
    marks = [(m.start(), m) for m in SECTION.finditer(text)]
    out: dict[tuple[str, str, str], list[tuple[float, float, float, float]]] = {}
    for idx, (pos, m) in enumerate(marks):
        end = marks[idx + 1][0] if idx + 1 < len(marks) else len(text)
        block = text[pos:end]
        # 只取 lms 字段之前的部分，避免把百分位表当成 LMS
        lms_part = block.split("percentiles:", 1)[0]
        rows = [(float(a), float(l), float(mm), float(s)) for a, l, mm, s in ROW.findall(lms_part)]
        key = (m.group(1), m.group(2).lower(), "male" if m.group(3) == "Male" else "female")
        if rows:
            out[key] = rows
    return out


def render(data: dict) -> str:
    lines = [
        '"""生长标准 LMS 参数（自动生成，请勿手改）。',
        "",
        "数据来源：app_end/utils/whoData.ts、app_end/utils/fentonData.ts",
        "  - WHO  : WHO Child Growth Standards，横轴为月龄(month)",
        "  - FENTON: Fenton 3rd-generation preterm charts，横轴为胎龄周(week)，体重单位 g",
        "",
        "生成命令：python scripts/sync_lms_from_ts.py",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "# {(standard, metric, gender): [(x, L, M, S), ...]}",
        "LMS_TABLE: dict[tuple[str, str, str], list[tuple[float, float, float, float]]] = {",
    ]
    for key in sorted(data):
        std, metric, gender = key
        rows = data[key]
        lines.append(f'    ("{std}", "{metric}", "{gender}"): [')
        for a, l, m, s in rows:
            lines.append(f"        ({a!r}, {l!r}, {m!r}, {s!r}),")
        lines.append("    ],")
    lines.append("}")
    lines.append("")
    lines.append("STANDARD_AXIS_UNIT = {\"who\": \"month\", \"fenton\": \"week\"}")
    lines.append("STANDARD_VALUE_UNIT = {\"who\": {\"weight\": \"kg\", \"height\": \"cm\", \"head\": \"cm\"},")
    lines.append("                       \"fenton\": {\"weight\": \"g\", \"height\": \"cm\", \"head\": \"cm\"}}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    data: dict = {}
    for name in ("whoData.ts", "fentonData.ts"):
        data.update(parse_file(TS_DIR / name))
    if not data:
        print("未解析到任何 LMS 数据，请检查 TS 文件格式", file=sys.stderr)
        return 1
    content = render(data)
    if "--check" in sys.argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        ok = current == content
        print("一致" if ok else "不一致，请重新生成")
        return 0 if ok else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(content, encoding="utf-8")
    total = sum(len(v) for v in data.values())
    print(f"已生成 {OUT.relative_to(ROOT)}：{len(data)} 张表 / {total} 个 LMS 点")
    for key in sorted(data):
        rows = data[key]
        print(f"  {key[0]:7s} {key[1]:7s} {key[2]:6s} {len(rows):3d}点  x:{rows[0][0]:g}~{rows[-1][0]:g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
