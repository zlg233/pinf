"""三级预警 → 推送消息的适配层。

分工里「根据预警结果匹配护理内容、完成微信消息推送」由黄北柱那条线做。这里不重复
实现推送通道，只把预警结果整理成推送模块可以直接消费的结构，把两件事分开：

- **什么时候推、推到多急**：由预警等级决定（红色立即、橙色当日、黄色进周报）
- **推什么字**：整理成微信订阅消息的 `thing/date/phrase` 字段，并保证不超字数

微信订阅消息的 `thing` 类字段上限 20 个字符，超了整个消息会被拒，这一层负责截断，
不让上游再各自记一遍规则。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

# 微信订阅消息字段：thing 限 20 字、time 为 YYYY年MM月DD日 HH:MM
LEVEL_LABEL = {"green": "正常", "yellow": "黄色预警", "orange": "橙色预警", "red": "红色预警"}
LEVEL_REMARK = {
    "red": "请尽快查看成长评估并咨询儿科",
    "orange": "请查看成长曲线并持续复测",
    "yellow": "请打开萌芽护航查看成长曲线",
}

# 推送优先级：red 走即时，orange 走当日，yellow 进每周汇总，green 不推
PUSH_POLICY: dict[str, dict] = {
    "red": {"channel": "immediate", "delayMinutes": 0, "repeat": False},
    "orange": {"channel": "same_day", "delayMinutes": 60, "repeat": False},
    "yellow": {"channel": "weekly_digest", "delayMinutes": 0, "repeat": False},
    "green": {"channel": "none", "delayMinutes": 0, "repeat": False},
}

THING_MAX = 20   # 微信 thing 类字段字符上限
PHRASE_MAX = 5   # 微信 phrase 类字段上限


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip().replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


@dataclass
class NotificationPayload:
    type: str
    priority: str
    channel: str
    title: str
    body: str
    template_key: str
    data: dict = field(default_factory=dict)
    dedupe_key: str = ""
    scheduled_at: str | None = None

    def to_dict(self) -> dict:
        return {
            "type": self.type,
            "priority": self.priority,
            "channel": self.channel,
            "title": self.title,
            "body": self.body,
            "templateKey": self.template_key,
            "data": self.data,
            "dedupeKey": self.dedupe_key,
            "scheduledAt": self.scheduled_at,
        }


def build_alert_notification(
    *,
    baby_id: int,
    baby_name: str,
    alert: dict,
    risk: dict | None = None,
    now: datetime | None = None,
) -> NotificationPayload | None:
    """按预警等级生成推送载荷。green 不推送，返回 None。"""
    now = now or datetime.utcnow()
    level = (alert or {}).get("level", "green")
    if level not in PUSH_POLICY or level == "green":
        return None

    reasons = (alert or {}).get("reasons") or []
    top = reasons[0] if reasons else {}
    title = LEVEL_LABEL.get(level, "生长提醒")

    body_parts = []
    if top.get("title"):
        body_parts.append(top["title"])
    if risk and risk.get("label"):
        body_parts.append(f"综合风险{risk['label']}")
    if len(reasons) > 1:
        body_parts.append(f"另有 {len(reasons) - 1} 项信号")
    body = "，".join(body_parts) or "生长监测发现需要关注的信号"

    policy = PUSH_POLICY[level]
    template_key = {"red": "growth_alert_urgent",
                    "orange": "growth_alert_notice",
                    "yellow": "growth_alert_digest"}[level]

    # 对齐微信订阅消息模板 #4060「日程提醒」字段：
    # thing1(日程主题)、thing2(日程描述)、thing3(备注)、time8(日程时间)
    remark = LEVEL_REMARK.get(level, "请打开萌芽护航查看成长曲线")
    data = {
        "thing1": _clip(f"{baby_name}·{title}", THING_MAX),
        "thing2": _clip(body, THING_MAX),
        "thing3": _clip(remark, THING_MAX),
        "time8": now.strftime("%Y年%m月%d日 %H:%M"),
    }

    return NotificationPayload(
        type="growth_alert",
        priority=level,
        channel=policy["channel"],
        title=f"{baby_name}：{title}",
        body=body,
        template_key=template_key,
        data=data,
        dedupe_key=f"growth_alert:{baby_id}:{level}:{now.strftime('%Y-%m-%d')}",
        scheduled_at=((now + timedelta(minutes=policy["delayMinutes"])).isoformat()
                      if policy["delayMinutes"] else None),
    )


def should_push(previous_level: str | None, current_level: str) -> bool:
    """避免同一等级天天推。只在等级升高、或从正常变为异常时推。"""
    order = {"green": 0, "yellow": 1, "orange": 2, "red": 3}
    prev = order.get((previous_level or "green").lower(), 0)
    cur = order.get((current_level or "green").lower(), 0)
    return cur > prev and cur > 0
