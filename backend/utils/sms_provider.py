"""短信验证码发送抽象层（预留阿里云 Dysmsapi，支持免发版热上线）。"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import secrets
from urllib.parse import quote
import requests

logger = logging.getLogger(__name__)

DEFAULT_ALIYUN_ENDPOINT = "https://dysmsapi.aliyuncs.com/"


class SmsDeliveryError(Exception):
    """短信通道发送失败。"""


def _percent_encode(value: str) -> str:
    return quote(str(value), safe="-_.~")


def is_aliyun_sms_configured(config) -> bool:
    """判断阿里云短信参数是否齐备且未被显式关闭。"""
    provider = str(config.get("SMS_PROVIDER", "auto") or "auto").strip().lower()
    if provider == "none":
        return False
    if provider not in ("auto", "aliyun"):
        return False

    required = (
        "ALIYUN_SMS_ACCESS_KEY_ID",
        "ALIYUN_SMS_ACCESS_KEY_SECRET",
        "ALIYUN_SMS_SIGN_NAME",
        "ALIYUN_SMS_TEMPLATE_CODE",
    )
    return all(bool(str(config.get(key, "") or "").strip()) for key in required)


def is_sms_login_enabled(config) -> bool:
    """供 /api/settings/features 使用：配好阿里云即自动亮起，无需小程序重新发版。"""
    if is_aliyun_sms_configured(config):
        return True
    return bool(config.get("FEATURE_SMS_LOGIN", False))


def parse_debug_phone_allowlist(raw) -> set[str]:
    if not raw:
        return set()
    if isinstance(raw, (list, tuple, set)):
        items = raw
    else:
        items = str(raw).split(",")
    return {str(item).strip() for item in items if str(item).strip()}


def sign_aliyun_rpc_params(params: dict[str, str], access_key_secret: str) -> dict[str, str]:
    """按阿里云 RPC V2 规范计算 HMAC-SHA1 签名并返回完整查询参数。"""
    sorted_items = sorted((k, v) for k, v in params.items() if k != "Signature")
    canonicalized = "&".join(f"{_percent_encode(k)}={_percent_encode(v)}" for k, v in sorted_items)
    string_to_sign = f"GET&%2F&{_percent_encode(canonicalized)}"
    digest = hmac.new(
        f"{access_key_secret}&".encode("utf-8"),
        string_to_sign.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    signature = base64.b64encode(digest).decode("utf-8")
    signed = dict(params)
    signed["Signature"] = signature
    return signed


def send_aliyun_sms_code(phone: str, code: str, config) -> None:
    """调用阿里云 Dysmsapi SendSms 发送验证码短信。"""
    access_key_id = str(config.get("ALIYUN_SMS_ACCESS_KEY_ID", "")).strip()
    access_key_secret = str(config.get("ALIYUN_SMS_ACCESS_KEY_SECRET", "")).strip()
    sign_name = str(config.get("ALIYUN_SMS_SIGN_NAME", "")).strip()
    template_code = str(config.get("ALIYUN_SMS_TEMPLATE_CODE", "")).strip()
    endpoint = str(config.get("ALIYUN_SMS_ENDPOINT", DEFAULT_ALIYUN_ENDPOINT) or DEFAULT_ALIYUN_ENDPOINT).strip()
    timeout = int(config.get("ALIYUN_SMS_TIMEOUT_SECONDS", 10))

    if not all([access_key_id, access_key_secret, sign_name, template_code]):
        raise SmsDeliveryError("短信通道未完整配置")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    nonce = secrets.token_hex(16)
    base_params = {
        "AccessKeyId": access_key_id,
        "Action": "SendSms",
        "Format": "JSON",
        "PhoneNumbers": phone,
        "RegionId": str(config.get("ALIYUN_SMS_REGION_ID", "cn-hangzhou") or "cn-hangzhou"),
        "SignName": sign_name,
        "SignatureMethod": "HMAC-SHA1",
        "SignatureNonce": nonce,
        "SignatureVersion": "1.0",
        "TemplateCode": template_code,
        "TemplateParam": json.dumps({"code": code}, ensure_ascii=False),
        "Timestamp": timestamp,
        "Version": "2017-05-25",
    }
    signed_params = sign_aliyun_rpc_params(base_params, access_key_secret)

    try:
        resp = requests.get(endpoint, params=signed_params, timeout=timeout)
        payload = resp.json()
    except Exception as exc:
        logger.warning("阿里云短信请求异常: phone_tail=%s err=%s", phone[-4:], exc)
        raise SmsDeliveryError("短信发送失败，请稍后重试") from exc

    if resp.status_code != 200 or payload.get("Code") != "OK":
        logger.warning(
            "阿里云短信返回失败: status=%s code=%s message=%s",
            resp.status_code,
            payload.get("Code"),
            payload.get("Message"),
        )
        raise SmsDeliveryError("短信发送失败，请稍后重试")
