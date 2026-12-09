# 生长监测与智能预警

对应分工文档中「生长监测与智能预警」一栏的全部内容，以及老师在群里指派的
「按医学规则实现分级预警」。

## 这一层解决什么问题

家长端录进来的身高体重头围是「一条条数值」，护理端需要的是「这个孩子现在要不要管」。
中间缺三样东西：把数值换成同龄可比位置的尺子（Z 分数）、把位置和变化换成行动等级的
规则（黄/橙/红）、以及把规则结论换成家长能读懂的话（解读）。本模块就是这三样。

## 调用方式

```python
from services.growth import evaluate_baby

result = evaluate_baby(
    birthday="2026-05-01", gender="男",
    gestational_weeks=30, due_date="2026-07-10",
    records=[
        {"metric": "weight", "value": 6.82, "unit": "kg", "recordedAt": "2026-11-28"},
        {"metric": "height", "value": 65.1, "unit": "cm", "recordedAt": "2026-11-28"},
        {"metric": "head",   "value": 42.1, "unit": "cm", "recordedAt": "2026-11-28"},
    ],
    feeding={"poor_feeding_days": 0},        # 可选，来自护理端
    development={},                          # 可选，来自护理端
    with_narrative=True,                     # 是否调用大模型生成解读
)
```

一次返回：清洗统计 + 数据问题、每项指标的 Z 分数与序列、黄/橙/红结论与触发依据、
未来 4 周趋势预测、正常/关注/高风险综合判定、建议动作、给家长与护士的解读文案。

HTTP 接口见 `routes/growth_alert.py`：

| 方法 | 路径 | 用途 |
|---|---|---|
| POST/GET | `/api/babies/<id>/growth/assessment` | 完整评估 |
| GET | `/api/babies/<id>/growth/alert` | 只要预警结论（轻量） |
| POST | `/api/growth/preview` | 不落库试算 |
| GET | `/api/growth/standards` | 生长标准数据自检 |

## 模块划分

| 文件 | 职责 |
|---|---|
| `standards.py` | LMS 插值、Z 分数（含 WHO \|Z\|>3 分段校正）、Z↔百分位 |
| `age.py` | 实际月龄 / 矫正月龄 / PMA 周龄 |
| `cleaning.py` | 单位归一、可信区间拦截、重复合并、串行回退标记 |
| `alerts.py` | 黄/橙/红三级预警规则引擎（16 类规则） |
| `forecast.py` | 未来 N 周趋势预测（Theil-Sen + 阻尼外推） |
| `risk.py` | 生长 × 喂养 × 发育 融合成 正常/关注/高风险 |
| `llm.py` | 把结构化结论翻译成家长/护士可读文案，失败自动降级 |
| `rules.py` | 全部阈值，供儿科调整 |
| `validation.py` | 生长标准数据锚点自检 |
| `feeding_context.py` | 喂养日记聚合（连续喂养困难天数、每公斤日奶量对比） |
| `care_bridge.py` | 与个性化照护计划的等级合并、色卡统一、数据回流 |
| `notify.py` | 三级预警 → 推送载荷（优先级、微信字段截断、去重键） |
| `lms_override.py` | 儿科校对后的 LMS 覆盖表（不存在则用内置表） |
| `lms_data.py` | 由 `scripts/sync_lms_from_ts.py` 从前端 TS 数据自动生成，勿手改 |

## 三级预警规则清单

| 代码 | 触发条件 | 等级 |
|---|---|---|
| `Z_SEVERE_LOW` | 任一指标 Z < -3 | 红 |
| `Z_MODERATE_LOW` | -3 ≤ Z < -2 | 橙 |
| `Z_MILD_LOW` | -2 ≤ Z < -1 | 黄 |
| `Z_MILD_HIGH` | 2 < Z ≤ 3 | 黄 |
| `Z_HIGH` | Z > 3 | 橙 |
| `VELOCITY_SEVERE` | 增速 < 同龄期望 30% | 红 |
| `VELOCITY_DEFICIT` | 增速 < 同龄期望 60% | 橙 |
| `CENTILE_CROSSING_SEVERE` | 相邻两点 ΔZ ≤ -1.34 | 红 |
| `CENTILE_CROSSING` | 相邻两点 ΔZ ≤ -0.67 | 橙 |
| `SUSTAINED_DECLINE` | 连续 3 点单调下降且累计 ≤ -0.67 | 橙 |
| `WASTING_SEVERE` / `WASTING_SUSPECT` | 体重 Z − 身长 Z ≤ -2.0 / -1.0 | 红 / 橙 |
| `HEAD_LOW` / `HEAD_HIGH` | 头围 Z < -2 / > +3 | 橙 |
| `FORECAST_BREAK` | 预测 4 周内跌破 -2SD | 黄 |
| `FORECAST_DECLINE` | 预测 4 周下降 ≥ 0.67 SD | 黄 |

整体等级取所有触发项中的最高级。阈值全部在 `rules.py`，可通过
`AlertRules.from_dict()` 覆盖，不需要改代码。

## 喂养与发育数据

原先风险识别里「喂养」「发育」两个入参是空的，只能由调用方手工传布尔值。现在护理端
按天记喂养日记、按次录发育评估，聚合由 `feeding_context.py` 完成：

- **连续喂养困难天数**：从最近一天往前逐日回溯，遇无记录即中断
- **奶量与生长不匹配**：用「实际每公斤日奶量」对比 150 ml/(kg·d)，低于 80% 判定
- **拒奶 / 呛奶**：要求窗口内出现 ≥2 天，单次不算异常
- **数据陈旧**：最后一次记录超过一个窗口时锚定在该日，并标注 `stale`

接口：`POST /api/babies/{id}/feeding`（同日覆盖）、`POST /api/babies/{id}/development`。

## 与照护计划的风险等级打通

`utils/care_plan_engine.py` 自带一套 `risk_level`，判的是近况自查（体温/呼吸/精神/奶量）；
本模块判的是纵向生长（Z/速度/跨线）。两边各自都成立，但对外都叫「风险等级」，
会出现同一孩子两边不同色。`care_bridge.merge_levels()` 取较严重者作为对外唯一等级，
保留双方原始等级与分歧原因，并统一色卡。**不修改照护计划任何代码**，零回归风险。

## 两个已知限制

1. **仓库内置的 Fenton LMS 参数有量级错误**（40 周男婴体重中位数被写成 1677 g，
   实际约 3500 g）。`validation.py` 用锚点自检拦截，检测到问题时自动降级为
   WHO + 矫正月龄。数据修好后自检通过，会自动切回 Fenton。
2. **WHO 表只覆盖 0~36 月**。超出部分不再静默丢弃，而是通过 `coverage` 字段显式返回
   「哪个指标有几条未参与分级」，前端可以直接提示。

## 数据修复通道

儿科提供 Fenton 2013 原表后：

```bash
python scripts/fenton_repair.py --emit-template          # 取 CSV 模板
python scripts/fenton_repair.py --csv xxx.csv --dry-run  # 用 4 个锚点校验
python scripts/fenton_repair.py --csv xxx.csv            # 通过后写入覆盖表
```

自检通过即自动切回 Fenton，不需改代码；删除 `lms_override.py` 即回退。
需求说明见 `docs/specs/生长曲线数据需求说明.md`。

## 测试

```bash
cd backend
python services/growth/tests/test_growth.py     # 60 项，无需 pytest
python -m pytest                                 # 全库 318 项
```

前端领域层（Z 分数 / SD 参考线 / 色卡，与后端算法同源）：

```bash
node --experimental-strip-types scripts/check_growth_metrics.ts
```
