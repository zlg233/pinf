"""用大模型把结构化评估结果翻译成家长能读懂的说明。

分工文档里这块的要求是「把结论输出给家长和护理端」。数值引擎给的是 Z 分数和规则
代码，家长看不懂；护理端要的是可执行的话。所以这里做一层「结构化事实 → 自然语言」
的转换，而不是让模型自己去算。

**边界（写死在提示词里，也写在这里）**：
- 模型只能解释已经算好的数值，不允许自行修改 Z 分数或预警等级；
- 不做诊断，不给药物剂量，红色预警必须导向线下就医；
- 调用失败时自动降级为模板文案，保证接口永远有结果。

密钥从环境变量 `DEEPSEEK_API_KEY` 读取，不落库、不进代码库。
"""

from __future__ import annotations

from collections import OrderedDict
import copy
import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_BASE = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEFAULT_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
# deepseek-flash 是推理模型，会先消耗 reasoning tokens 再产出正文。
# 解读任务本身很轻，用 low 档位省算力，同时把 max_tokens 留足，
# 否则推理把额度吃光后 content 会是空字符串（表现为 JSON 解析失败）。
DEFAULT_EFFORT = os.environ.get("DEEPSEEK_EFFORT", "low")
MAX_TOKENS = int(os.environ.get("DEEPSEEK_MAX_TOKENS", "3000"))
TIMEOUT = float(os.environ.get("DEEPSEEK_TIMEOUT", "25"))

_CACHE_LOCK = threading.Lock()
_cache: OrderedDict[str, tuple[float, dict]] = OrderedDict()
_CACHE_MAX = 256
_CACHE_TTL_SECONDS = 3600.0

SYSTEM_PROMPT = """你是「早护通」早产儿随访系统的健康解读助手，服务对象是早产儿家长和随访护士。

你会收到一份由数值引擎算好的结构化评估（Z 分数、预警等级、趋势预测、风险识别结果）。
你的任务只是把这些数字**翻译成人话**，绝对不允许自己重新判断等级或修改任何数值。

硬性要求：
1. 不做疾病诊断，不推荐具体药物、剂量或补剂品牌。
2. 红色预警必须明确建议尽快线下就医（48 小时内），不能只用「注意观察」带过。
3. 早产儿的月龄一律按矫正月龄表述，不要用实际月龄。
4. 语气温和、具体、可执行，避免制造焦虑，也不要用「肯定没事」这类绝对化承诺。
5. 只能使用输入里出现的数值，不得编造任何未提供的测量值或病史。

只输出 JSON，不要加 markdown 代码块，格式：
{
  "headline": "一句话结论（不超过30字）",
  "summary": "2-3句话说明当前生长情况，引用具体Z分数",
  "familyTips": ["给家长的3-4条具体可执行建议"],
  "nurseNote": "给随访护士的一条处置提示",
  "watchPoints": ["未来2-4周需要重点观察的2-3个信号"]
}"""


def _get_setting(name: str, default: str) -> str:
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            val = current_app.config.get(name)
            if val is not None and str(val).strip():
                return str(val).strip()
    except Exception:  # pragma: no cover - 无 Flask 上下文或未安装时回退环境变量
        pass
    env_val = os.environ.get(name)
    if env_val is not None and env_val.strip():
        return env_val.strip()
    return default


def _api_key() -> str:
    return _get_setting("DEEPSEEK_API_KEY", "")


def _base_url() -> str:
    return _get_setting("DEEPSEEK_BASE_URL", "https://api.deepseek.com")


def _model() -> str:
    return _get_setting("DEEPSEEK_MODEL", "deepseek-flash")


def _effort() -> str:
    return _get_setting("DEEPSEEK_EFFORT", "low")


def _max_tokens() -> int:
    try:
        return max(256, int(_get_setting("DEEPSEEK_MAX_TOKENS", "3000")))
    except (TypeError, ValueError):
        return 3000


def _timeout() -> float:
    try:
        return max(1.0, float(_get_setting("DEEPSEEK_TIMEOUT", "25")))
    except (TypeError, ValueError):
        return 25.0


def available() -> bool:
    return bool(_api_key())


def clear_cache() -> None:
    """清空解读缓存（供测试或运维重置）。"""
    with _CACHE_LOCK:
        _cache.clear()


def _post(payload: dict, key: str) -> dict:
    req = urllib.request.Request(
        f"{_base_url().rstrip('/')}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=_timeout()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fingerprint(facts: dict) -> str:
    raw = json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _get_cached(fp: str) -> dict | None:
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _cache.get(fp)
        if entry is None:
            return None
        ts, val = entry
        if now - ts > _CACHE_TTL_SECONDS:
            _cache.pop(fp, None)
            return None
        _cache.move_to_end(fp)
        return copy.deepcopy(val)


def _set_cached(fp: str, result: dict) -> None:
    if _CACHE_MAX <= 0:
        return
    with _CACHE_LOCK:
        _cache[fp] = (time.monotonic(), copy.deepcopy(result))
        _cache.move_to_end(fp)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)


def narrate(facts: dict, *, use_cache: bool = True) -> dict:
    """把结构化评估转成解读文案。失败时返回模板结果，`source` 标明来源。"""
    key = _api_key()
    if not key:
        return {**fallback(facts), "source": "template", "reason": "未配置模型服务，已自动切换为规则模板解读"}

    fp = _fingerprint(facts)
    if use_cache:
        cached = _get_cached(fp)
        if cached is not None:
            return {**cached, "cached": True}

    model_name = _model()
    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(facts, ensure_ascii=False, indent=2)},
        ],
        "temperature": 0.3,
        "max_tokens": _max_tokens(),
        "effort": _effort(),
        "response_format": {"type": "json_object"},
    }

    for attempt in (1, 2):
        try:
            data = _post(payload, key)
            choice = data["choices"][0]
            content = (choice["message"].get("content") or "").strip()
            if not content:
                # 推理 tokens 把额度吃光时 content 会为空，再给一轮更大的预算
                raise ValueError(
                    f"模型返回空内容（finish_reason={choice.get('finish_reason')}）"
                )
            parsed = json.loads(content)
            result = {
                "headline": str(parsed.get("headline", "")).strip(),
                "summary": str(parsed.get("summary", "")).strip(),
                "familyTips": [str(x) for x in parsed.get("familyTips", [])][:5],
                "nurseNote": str(parsed.get("nurseNote", "")).strip(),
                "watchPoints": [str(x) for x in parsed.get("watchPoints", [])][:4],
                "source": "llm",
                "model": data.get("model", model_name),
                "usage": data.get("usage", {}),
            }
            if not result["summary"]:
                raise ValueError("模型返回缺少 summary")
            if use_cache:
                _set_cached(fp, result)
            return copy.deepcopy(result)
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, json.JSONDecodeError) as exc:
            log.warning("DeepSeek 解读第 %d 次失败: %s", attempt, exc)
            if attempt == 2:
                return {**fallback(facts), "source": "template", "reason": "模型服务暂不可用，已自动切换为规则模板解读"}
    return {**fallback(facts), "source": "template", "reason": "模型服务暂不可用，已自动切换为规则模板解读"}


def fallback(facts: dict) -> dict:
    """无模型时的确定性文案。宁可朴素，也不能瞎说。"""
    alert = facts.get("alert", {})
    level = alert.get("level", "green")
    label = alert.get("levelLabel", "正常")
    metrics = facts.get("metrics", {})
    risk = facts.get("risk", {})

    parts = []
    for key in ("weight", "height", "head"):
        m = metrics.get(key)
        if m and m.get("z") is not None:
            parts.append(f"{m['label']} Z={m['z']:.2f}（第{m.get('percentile', 0):.1f}百分位）")

    summary = "；".join(parts) if parts else "暂无足够的生长记录用于评估"
    tips_map = {
        "red": ["48 小时内到新生儿/儿童保健门诊就诊，带上全部生长记录",
                "就诊前记录近 3 天每日奶量与喂养次数",
                "注意有无呕吐、腹泻、发热、精神差"],
        "orange": ["1 周内复测身高体重头围，固定同一时段与同一秤具",
                   "记录每日奶量与喂养次数的喂养日记",
                   "按随访计划安排门诊复核"],
        "yellow": ["每 2 周测量一次，观察曲线是否回到原通道",
                   "保证喂养频次，注意每次喂养是否有效吸吮"],
        "green": ["保持现有喂养与记录节奏", "按常规随访计划复测"],
    }
    return {
        "headline": f"当前生长评估：{label}",
        "summary": summary,
        "familyTips": tips_map.get(level, tips_map["green"]),
        "nurseNote": f"综合风险等级：{risk.get('label', '未评估')}；触发规则：{risk.get('matchedRule', '-')}",
        "watchPoints": ["体重增速是否持续低于同龄期望",
                        "是否出现拒奶、呛奶或频繁呕吐",
                        "曲线是否继续跨百分位带下滑"],
    }


def build_facts(assessment: dict) -> dict:
    """从评估结果里挑出「模型需要、且允许知道」的字段，剔除身份信息。"""
    metrics = {}
    for key, m in (assessment.get("metrics") or {}).items():
        if not m.get("latest"):
            continue
        latest = m["latest"]
        metrics[key] = {
            "label": m.get("label", key),
            "z": latest.get("z"),
            "percentile": latest.get("percentile"),
            "value": latest.get("value"),
            "unit": latest.get("unit"),
            "trend": m.get("trend"),
        }
    return {
        "profile": assessment.get("profile", {}),
        "standard": assessment.get("standard", {}),
        "metrics": metrics,
        "alert": {
            "level": assessment.get("alert", {}).get("level"),
            "levelLabel": assessment.get("alert", {}).get("levelLabel"),
            "reasons": [
                {"title": r.get("title"), "detail": r.get("detail")}
                for r in (assessment.get("alert", {}).get("reasons") or [])
            ][:6],
        },
        "forecast": {
            k: {"trendLabel": v.get("trendLabel"), "verdict": v.get("verdict")}
            for k, v in (assessment.get("forecast") or {}).items()
        },
        "risk": {
            "label": assessment.get("risk", {}).get("label"),
            "matchedRule": assessment.get("risk", {}).get("matchedRule"),
        },
    }
