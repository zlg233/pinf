"""生长监测与智能预警（崔清剑负责模块）。

对外只暴露三层：

- `evaluate_baby()`  一次调用拿到完整评估（清洗 → Z 分数 → 三级预警 → 趋势预测 → 综合风险）
- `AlertRules`       规则阈值，供儿科/护理团队调整
- 各子模块           需要单独复用时按需导入

    from services.growth import evaluate_baby
    result = evaluate_baby(birthday=..., gender="男", records=[...])
"""

from .age import BabyProfile
from .rules import LEVEL_COLOR, LEVEL_LABEL, LEVEL_ORDER, AlertRules
from .service import CHART_Z_LINES, METRICS, evaluate_baby

__all__ = [
    "evaluate_baby",
    "AlertRules",
    "BabyProfile",
    "LEVEL_LABEL",
    "LEVEL_COLOR",
    "LEVEL_ORDER",
    "CHART_Z_LINES",
    "METRICS",
]

__version__ = "1.0.0"
