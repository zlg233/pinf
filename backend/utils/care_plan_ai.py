"""方案 C 第二层：复用 n8n / DeepSeek 的个性化《本周 5 大重点》润色定制器。

安全约束：
1. 红色信号（riskLevel == 'red'）绝对不调用 AI，直接走第一层急诊熔断。
2. AI 只能润色 `weeklyFocus` 的 5 段文案，绝不覆盖第一层算出的 `riskLevel`、`pauseRoutinePlan`、
   `recommendedDailyMilkMl`（含 200 mL/(kg·d) 硬上限）或 `dailyTasks` / `weeklyTasks`。
3. 未配置 `N8N_CARE_PLAN_WEBHOOK_URL`、网络异常、超时或返回 JSON 字段缺失时，无缝降级回第一层标准文案。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import requests
from flask import current_app
from requests.auth import HTTPBasicAuth

logger = logging.getLogger(__name__)

REQUIRED_FOCUS_KEYS = (
    "feedingObservation",
    "growthMonitoring",
    "homeCareTasks",
    "riskObservation",
    "followUpAdvice",
)


def _post_care_plan_webhook(url: str, payload: dict[str, Any], auth: HTTPBasicAuth | None, timeout: int) -> Any:
    resp = requests.post(url, json=payload, auth=auth, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _extract_focus_dict(raw_response: Any) -> dict[str, str] | None:
    candidate = raw_response
    if isinstance(candidate, dict):
        if isinstance(candidate.get("weeklyFocus"), dict):
            candidate = candidate["weeklyFocus"]
        elif isinstance(candidate.get("answer"), str):
            text = candidate["answer"].strip()
            if text.startswith("```"):
                text = text.strip("`").removeprefix("json").strip()
            try:
                parsed = json.loads(text)
                candidate = parsed.get("weeklyFocus", parsed) if isinstance(parsed, dict) else None
            except ValueError:
                return None

    if not isinstance(candidate, dict):
        return None

    cleaned: dict[str, str] = {}
    for key in REQUIRED_FOCUS_KEYS:
        val = candidate.get(key)
        if not isinstance(val, str) or not val.strip():
            return None
        cleaned[key] = val.strip()
    return cleaned


def customize_weekly_focus_via_n8n(
    evaluation: dict[str, Any],
    baby: dict[str, Any],
    profile: dict[str, Any],
    checkin: dict[str, Any],
) -> tuple[dict[str, str], bool]:
    """返回 (weekly_focus_dict, ai_generated_bool)。"""
    baseline_focus = dict(evaluation["weeklyFocus"])

    if evaluation.get("riskLevel") == "red" or evaluation.get("pauseRoutinePlan"):
        return baseline_focus, False

    webhook_url = (current_app.config.get("N8N_CARE_PLAN_WEBHOOK_URL") or "").strip()
    if not webhook_url:
        return baseline_focus, False

    timeout = int(current_app.config.get("N8N_CARE_PLAN_TIMEOUT_SECONDS", 15))
    user = current_app.config.get("N8N_BASIC_AUTH_USER")
    password = current_app.config.get("N8N_BASIC_AUTH_PASSWORD")
    auth = HTTPBasicAuth(user, password) if (user and password) else None

    prompt = (
        "你是早产儿专科随访护理助手。请严格基于下面医学规则引擎已核定的宝宝数据与阶段标准框架，"
        "为家长生成亲切、简明、易扫读的《本周 5 大个性化护理重点》。\n"
        "排版要求（极其重要）：\n"
        "- 每个重点写成 2~4 条简洁要点，每条单独占一行（用 \\n 分隔），每条控制在 18~36 字；\n"
        "- 先说核心数字或具体动作，再说注意事项，禁止堆成一整段难以阅读的长段落；\n"
        "- 不要使用 Markdown 符号（如 **、#），保持清爽纯文本短句。\n"
        "硬性医学约束：严禁更改引擎算出的参考奶量区间、200 mL/(kg·d) 安全上限、阶段编号及绿/橙风险结论；"
        "不推荐任何自行调整强化剂或处方药的行为。\n"
        "请只返回严格 JSON 对象，包含 weeklyFocus 下的 5 个字符串键："
        "feedingObservation, growthMonitoring, homeCareTasks, riskObservation, followUpAdvice。"
    )

    payload = {
        "prompt": prompt,
        "baby": {
            "name": baby.get("name"),
            "gender": baby.get("gender"),
            "age": evaluation["age"],
            "nutritionRiskCategory": evaluation["nutritionRiskCategory"],
        },
        "profile": profile,
        "checkin": checkin,
        "engineVerdict": {
            "stageCode": evaluation["stageCode"],
            "stageName": evaluation["stageName"],
            "riskLevel": evaluation["riskLevel"],
            "metrics": evaluation["metrics"],
            "triggeredSignals": evaluation["triggeredSignals"],
            "baselineWeeklyFocus": baseline_focus,
        },
    }

    try:
        raw = _post_care_plan_webhook(webhook_url, payload, auth=auth, timeout=timeout)
        customized = _extract_focus_dict(raw)
        if customized is None:
            logger.warning("n8n 护理计划返回格式不符合 5 键契约，已自动降级为标准规则计划")
            return baseline_focus, False
        return customized, True
    except Exception as exc:  # noqa: BLE001 - AI 超时或失败必须 100% 降级回确定性模板
        logger.warning("n8n 护理计划定制调用失败 (%s)，已自动降级为标准规则计划", exc)
        return baseline_focus, False
