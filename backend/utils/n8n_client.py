import logging
import time
import requests
from requests.auth import HTTPBasicAuth
from flask import current_app

logger = logging.getLogger(__name__)


class N8nClientError(Exception):
    """n8n 调用错误。"""


def send_to_n8n(payload, timeout=None, retry=1):
    """调用 n8n webhook，返回 (data, error_message)。"""

    webhook_url = current_app.config.get("N8N_WEBHOOK_URL")
    if not webhook_url:
        return None, "AI 服务未配置"
    if timeout is None:
        timeout = current_app.config.get("N8N_TIMEOUT_SECONDS", 120)

    auth = None
    user = current_app.config.get("N8N_BASIC_AUTH_USER")
    password = current_app.config.get("N8N_BASIC_AUTH_PASSWORD")
    if user and password:
        auth = HTTPBasicAuth(user, password)

    for attempt in range(retry + 1):
        try:
            response = requests.post(webhook_url, json=payload, auth=auth, timeout=timeout)
            if response.status_code >= 400:
                logger.warning("n8n 返回异常状态码: status=%s", response.status_code)
                return None, "AI 服务暂时不可用，请稍后重试"
            try:
                return response.json(), None
            except ValueError:
                return None, "AI 响应格式异常"
        except requests.RequestException as exc:
            logger.warning("调用 n8n 失败 (attempt=%s): %s", attempt + 1, exc)
            if attempt < retry:
                time.sleep(0.5)
            else:
                return None, "AI 服务连接超时，请稍后重试"
    return None, "AI 服务连接超时，请稍后重试"
