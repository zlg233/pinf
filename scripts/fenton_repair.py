"""Fenton（或任意标准）LMS 数据修复通道。

内置 Fenton 参数与公认参考值不符，工程侧不能替儿科猜医学数据，所以留了这条通道：
儿科/老师把核对过的表按模板交过来，跑这个脚本生成覆盖文件，自检通过后系统自动
从「降级用 WHO」切回「用 Fenton」，不改任何业务代码。

用法：
    # 1) 生成 CSV 模板
    python scripts/fenton_repair.py --emit-template

    # 2) 填好后校验（不落盘，只看能不能通过锚点自检）
    python scripts/fenton_repair.py --csv fenton_2013.csv --dry-run

    # 3) 正式生成覆盖文件
    python scripts/fenton_repair.py --csv fenton_2013.csv

    # 4) 需要回退时删掉覆盖文件即可
    del backend\\services\\growth\\lms_override.py
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

OVERRIDE_PATH = BACKEND / "services" / "growth" / "lms_override.py"

TEMPLATE_HEADER = ["standard", "metric", "gender", "x", "L", "M", "S"]
# 只作形状示例，数值是示意值，不可直接用于生产
EXAMPLE_ROWS = [
    ["fenton", "weight", "male", "23", "0.12", "560", "0.13"],
    ["fenton", "weight", "male", "30", "0.02", "1400", "0.10"],
    ["fenton", "weight", "male", "40", "0.03", "3500", "0.10"],
    ["fenton", "height", "male", "40", "1.00", "50.5", "0.049"],
    ["fenton", "head", "male", "40", "1.00", "35.0", "0.054"],
]


def emit_template() -> Path:
    path = ROOT / "docs" / "specs" / "fenton_lms_template.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(TEMPLATE_HEADER)
        writer.writerows(EXAMPLE_ROWS)
    print(f"模板已生成：{path}")
    print("说明：x 为胎龄周（Fenton）或月龄（WHO）；体重 M 的单位是克，身长/头围是厘米。")
    return path


def read_csv(path: Path) -> dict[tuple[str, str, str], list[tuple[float, float, float, float]]]:
    if not path.exists():
        raise SystemExit(f"找不到文件：{path}")

    table: dict[tuple[str, str, str], list[tuple[float, float, float, float]]] = {}
    with path.open("r", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in TEMPLATE_HEADER if c not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"CSV 缺少列：{', '.join(missing)}")

        for lineno, row in enumerate(reader, start=2):
            try:
                standard = row["standard"].strip().lower()
                metric = row["metric"].strip().lower()
                gender = row["gender"].strip().lower()
                x = float(row["x"])
                L = float(row["L"])
                M = float(row["M"])
                S = float(row["S"])
            except (AttributeError, ValueError) as exc:
                raise SystemExit(f"第 {lineno} 行解析失败：{exc}")

            if standard not in ("who", "fenton"):
                raise SystemExit(f"第 {lineno} 行 standard 只能是 who / fenton")
            if metric not in ("weight", "height", "head"):
                raise SystemExit(f"第 {lineno} 行 metric 只能是 weight / height / head")
            if gender not in ("male", "female"):
                raise SystemExit(f"第 {lineno} 行 gender 只能是 male / female")
            if S <= 0 or S > 0.6:
                raise SystemExit(f"第 {lineno} 行 S={S} 不合理，正常范围 0.02~0.3 左右")

            table.setdefault((standard, metric, gender), []).append((x, L, M, S))

    for key, rows in table.items():
        rows.sort(key=lambda r: r[0])
        xs = [r[0] for r in rows]
        if len(xs) != len(set(xs)):
            raise SystemExit(f"{key} 存在重复的横轴取值")
        if len(rows) < 5:
            print(f"提示：{key} 只有 {len(rows)} 个点，插值精度可能不足（建议 ≥20 个点）")
    return table


def render(table: dict, source: str) -> str:
    lines = [
        '"""人工校对过的 LMS 参数覆盖表（由 scripts/fenton_repair.py 生成，请勿手改）。',
        "",
        f"数据来源：{source}",
        "",
        "存在本文件时，standards.py 会优先使用这里的数据；删除本文件即回退到内置表。",
        '"""',
        "",
        "# {(standard, metric, gender): [(x, L, M, S), ...]}",
        "LMS_TABLE_OVERRIDE: dict[tuple[str, str, str], list[tuple[float, float, float, float]]] = {",
    ]
    for key in sorted(table):
        std, metric, gender = key
        lines.append(f'    ("{std}", "{metric}", "{gender}"): [')
        for x, L, M, S in table[key]:
            lines.append(f"        ({x!r}, {L!r}, {M!r}, {S!r}),")
        lines.append("    ],")
    lines.append("}")
    lines.append("")
    lines.append(f'OVERRIDE_META = {{"source": {source!r}, "points": {sum(len(v) for v in table.values())}}}')
    lines.append("")
    return "\n".join(lines)


def check(table: dict) -> bool:
    """用覆盖表替换内存中的 LMS_TABLE，跑一遍锚点自检。"""
    from services.growth import standards, validation

    merged = {**standards.LMS_TABLE, **table}
    standards.LMS_TABLE = merged
    validation.LMS_TABLE = merged          # validation 在导入时绑定了名字，需同步替换
    validation._validation_cache.clear()
    result = validation.validate_standard("fenton")
    errors = [i for i in result if i["severity"] == "error"]

    print("\n=== Fenton 锚点自检 ===")
    if not errors:
        print("通过：40 周男婴体重/身长/头围与公认参考值一致")
        return True
    for item in errors:
        print(f"  ✗ [{item['code']}] {item['message']}")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Fenton LMS 数据修复通道")
    parser.add_argument("--csv", type=Path, help="按模板填好的 CSV")
    parser.add_argument("--emit-template", action="store_true", help="生成 CSV 模板")
    parser.add_argument("--dry-run", action="store_true", help="只校验，不写覆盖文件")
    args = parser.parse_args()

    if args.emit_template:
        emit_template()
        return 0
    if not args.csv:
        parser.print_help()
        return 2

    table = read_csv(args.csv)
    ok = check(table)
    if not ok and not args.dry_run:
        print("\n自检未通过，未写入覆盖文件。请核对数据后重试。")
        return 1

    if args.dry_run:
        print("\n[dry-run] 未写入文件。")
        return 0 if ok else 1

    OVERRIDE_PATH.write_text(render(table, str(args.csv.name)), encoding="utf-8")
    print(f"\n已写入 {OVERRIDE_PATH.relative_to(ROOT)}")
    print("重启后端即生效；如需回退，删除该文件即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
