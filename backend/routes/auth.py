import logging
import re
import requests
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import create_access_token
from werkzeug.security import generate_password_hash, check_password_hash
from models import db
from models.user import User
from models.baby import Baby
from models.appointment import Appointment
from models.growth import GrowthRecord
from models.chat import ChatMessage
from models.notification_subscription import NotificationSubscription
from models.device_token import DeviceToken
from models.verification_code import VerificationCode
from utils.wechat import get_wechat_user_info
from utils.wechat_mp import code2session, get_mp_access_token
from utils.auth import validate_request_data, token_required
from utils.rate_limit import check_rate_limit, get_client_ip
from utils.sms_provider import (
    SmsDeliveryError,
    is_aliyun_sms_configured,
    parse_debug_phone_allowlist,
    send_aliyun_sms_code,
)

auth_bp = Blueprint("auth", __name__)
logger = logging.getLogger(__name__)


def validate_phone(phone: str) -> bool:
    """验证手机号格式（中国大陆）"""
    pattern = r'^1[3-9]\d{9}$'
    return bool(re.match(pattern, phone))


def validate_password(password: str) -> bool:
    """密码规则：8-16 位，必须包含字母和数字。"""
    pattern = r'^(?=.*[A-Za-z])(?=.*\d)[A-Za-z\d]{8,16}$'
    return bool(re.match(pattern, password))


@auth_bp.route("/auth/phone/code", methods=["POST"])
@validate_request_data([{"name": "phone", "type": str}])
def send_phone_code(data):
    """发送手机验证码（优先阿里云短信通道；未开通时仅允许显式白名单非管理员测试号）。"""
    phone = data["phone"].strip()

    if not validate_phone(phone):
        return jsonify({"status": "error", "message": "手机号格式不正确"}), 400

    cfg = current_app.config
    window = int(cfg.get("RATE_LIMIT_SMS_WINDOW_SECONDS", 300))
    ip_ok, retry_after = check_rate_limit(
        "sms_ip", get_client_ip(), int(cfg.get("RATE_LIMIT_SMS_IP_MAX", 20)), window
    )
    if not ip_ok:
        return jsonify({"status": "error", "message": f"请求过于频繁，请 {retry_after} 秒后再试"}), 429

    phone_ok, retry_after = check_rate_limit(
        "sms_phone", phone, int(cfg.get("RATE_LIMIT_SMS_PHONE_MAX", 5)), window
    )
    if not phone_ok:
        return jsonify({"status": "error", "message": f"验证码获取过于频繁，请 {retry_after} 秒后再试"}), 429

    # 1. 已配置阿里云短信通道：真实发短信，响应绝不回传验证码明文
    if is_aliyun_sms_configured(cfg):
        code = VerificationCode.create_code(phone, valid_minutes=5)
        try:
            send_aliyun_sms_code(phone, code, cfg)
        except SmsDeliveryError as exc:
            return jsonify({"status": "error", "message": str(exc)}), 502
        return jsonify({
            "status": "success",
            "message": "验证码已发送",
            "data": {"message": "验证码已通过短信发送，5分钟内有效"},
        })

    # 2. 无短信通道时：仅当显式开启 ALLOW_DEBUG_SMS_CODE 且命中白名单（且非管理员）才返回调试验证码
    allow_debug = bool(cfg.get("ALLOW_DEBUG_SMS_CODE", False))
    allowlist = parse_debug_phone_allowlist(cfg.get("DEBUG_SMS_PHONE_ALLOWLIST", ""))
    if allow_debug and phone in allowlist:
        existing_user = User.query.filter_by(phone=phone).first()
        if existing_user and existing_user.role == "admin":
            return jsonify({"status": "error", "message": "管理员账号禁止使用调试验证码"}), 403
        code = VerificationCode.create_code(phone, valid_minutes=5)
        return jsonify({
            "status": "success",
            "message": "验证码已发送",
            "data": {
                "message": "验证码已发送，5分钟内有效",
                "code": code,
                "debug": "白名单测试模式：验证码已在响应中返回",
            },
        })

    return jsonify({
        "status": "error",
        "message": "短信服务暂未开通，请使用微信一键登录或密码登录",
    }), 503


@auth_bp.route("/auth/phone/login", methods=["POST"])
@validate_request_data([
    {"name": "phone", "type": str},
    {"name": "code", "type": str},
])
def phone_login(data):
    """手机号验证码登录：验证成功后自动注册新用户或登录已有用户。"""
    phone = data["phone"].strip()
    code = data["code"].strip()

    if not validate_phone(phone):
        return jsonify({"status": "error", "message": "手机号格式不正确"}), 400

    cfg = current_app.config
    auth_max = int(cfg.get("RATE_LIMIT_AUTH_MAX_ATTEMPTS", 10))
    auth_window = int(cfg.get("RATE_LIMIT_AUTH_WINDOW_SECONDS", 300))
    allowed, retry_after = check_rate_limit("phone_login", f"{get_client_ip()}:{phone}", auth_max, auth_window)
    if not allowed:
        return jsonify({"status": "error", "message": f"尝试次数过多，请 {retry_after} 秒后再试"}), 429

    if not VerificationCode.verify_code(phone, code):
        return jsonify({"status": "error", "message": "验证码错误或已过期"}), 400

    user = User.query.filter_by(phone=phone).first()
    if not user:
        user = User(phone=phone, role="user")
        db.session.add(user)
        db.session.commit()

    token = create_access_token(identity=str(user.id))

    return jsonify({
        "status": "success",
        "message": "登录成功",
        "data": {
            "token": token,
            "user": user.to_dict(),
            "need_set_password": user.password_hash is None,
        },
    })


@auth_bp.route("/auth/password/setup", methods=["POST"])
@validate_request_data([{"name": "password", "type": str}])
@token_required
def setup_password(data, current_user):
    """设置或修改登录密码（已设置过密码时必须校验 old_password）。"""
    password = data["password"]

    if not validate_password(password):
        return jsonify({
            "status": "error",
            "message": "密码需为8-16位字母+数字组合",
        }), 400

    if current_user.password_hash is not None:
        old_password = data.get("old_password")
        if not isinstance(old_password, str) or not old_password:
            return jsonify({
                "status": "error",
                "message": "修改密码请提供当前密码",
            }), 400
        if not check_password_hash(current_user.password_hash, old_password):
            return jsonify({
                "status": "error",
                "message": "当前密码错误",
            }), 400

    current_user.password_hash = generate_password_hash(password)
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": "密码设置成功",
        "data": {"user": current_user.to_dict()},
    })


@auth_bp.route("/auth/profile", methods=["PUT"])
@validate_request_data([{"name": "name", "type": str}])
@token_required
def update_profile(data, current_user):
    """
    更新用户资料（当前仅支持昵称）。
    """
    name = data["name"].strip()

    if not name:
        return jsonify({"status": "error", "message": "昵称不能为空"}), 400
    if len(name) > 50:
        return jsonify({"status": "error", "message": "昵称长度不能超过50个字符"}), 400

    current_user.name = name
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": "昵称更新成功",
        "data": {"user": current_user.to_dict()},
    })


@auth_bp.route("/auth/password/login", methods=["POST"])
@validate_request_data([
    {"name": "phone", "type": str},
    {"name": "password", "type": str},
])
def password_login(data):
    """
    手机号 + 密码登录
    """
    phone = data["phone"].strip()
    password = data["password"]

    if not validate_phone(phone):
        return jsonify({"status": "error", "message": "手机号格式不正确"}), 400

    if not validate_password(password):
        return jsonify({"status": "error", "message": "密码需为8-16位字母+数字组合"}), 400

    cfg = current_app.config
    auth_max = int(cfg.get("RATE_LIMIT_AUTH_MAX_ATTEMPTS", 10))
    auth_window = int(cfg.get("RATE_LIMIT_AUTH_WINDOW_SECONDS", 300))
    allowed, retry_after = check_rate_limit("password_login", f"{get_client_ip()}:{phone}", auth_max, auth_window)
    if not allowed:
        return jsonify({"status": "error", "message": f"尝试次数过多，请 {retry_after} 秒后再试"}), 429

    user = User.query.filter_by(phone=phone).first()
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
        return jsonify({"status": "error", "message": "手机号或密码错误"}), 400

    token = create_access_token(identity=str(user.id))

    return jsonify({
        "status": "success",
        "message": "登录成功",
        "data": {
            "token": token,
            "user": user.to_dict(),
            "need_set_password": False,
        },
    })


@auth_bp.route("/auth/wechat", methods=["POST"])
@validate_request_data(["code"])
def wechat_login(data):
    """微信登录（保留，可选）。"""
    code = data["code"]
    info, error = get_wechat_user_info(code)
    if error:
        return jsonify({"status": "error", "message": error}), 400

    openid = info.get("openid")
    user = User.query.filter_by(wx_openid=openid).first()
    if not user:
        user = User(wx_openid=openid, role="user")
        db.session.add(user)
        db.session.commit()

    token = create_access_token(identity=str(user.id))
    return jsonify({"status": "success", "message": "登录成功", "data": {"token": token, "user": user.to_dict()}})


@auth_bp.route("/auth/wechat/miniprogram", methods=["POST"])
@validate_request_data(["code"])
def wechat_miniprogram_login(data):
    """微信小程序登录 — 前端 wx.login() 获取 code → 后端换 openid + JWT"""
    code = data["code"]
    result = code2session(code)

    if 'errcode' in result:
        return jsonify({"status": "error", "message": result.get('errmsg', '微信登录失败')}), 400

    openid = result['openid']
    user = User.query.filter_by(wx_openid=openid).first()
    is_new_user = False
    if not user:
        user = User(wx_openid=openid, name=f'微信用户{openid[-4:]}', role="user")
        db.session.add(user)
        db.session.commit()
        is_new_user = True

    token = create_access_token(identity=str(user.id))
    return jsonify({
        "status": "success",
        "message": "登录成功",
        "data": {"token": token, "user": user.to_dict(), "is_new_user": is_new_user}
    })


@auth_bp.route("/auth/wechat/miniprogram/phone", methods=["POST"])
@token_required
@validate_request_data([{"name": "code", "type": str}])
def wechat_miniprogram_bind_phone(current_user, data):
    """微信小程序绑定手机号 — 必须已登录，仅绑定到当前 JWT 用户。"""
    code = data["code"]

    try:
        access_token = get_mp_access_token()
        url = f"https://api.weixin.qq.com/wxa/business/getuserphonenumber?access_token={access_token}"
        resp = requests.post(url, json={"code": code}, timeout=10)
        result = resp.json()
    except Exception as exc:
        logger.warning("微信小程序获取手机号异常: user_id=%s err=%s", current_user.id, exc)
        return jsonify({"status": "error", "message": "获取手机号失败，请稍后重试"}), 502

    if result.get("errcode", 0) != 0:
        return jsonify({"status": "error", "message": "获取手机号失败"}), 400

    phone_number = (result.get("phone_info") or {}).get("purePhoneNumber")
    if not phone_number:
        return jsonify({"status": "error", "message": "未获取到有效手机号"}), 400

    conflict = User.query.filter(User.phone == phone_number, User.id != current_user.id).first()
    if conflict:
        return jsonify({"status": "error", "message": "该手机号已绑定其他账号"}), 409

    current_user.phone = phone_number
    db.session.commit()

    return jsonify({
        "status": "success",
        "message": "手机号绑定成功",
        "data": {"user": current_user.to_dict()},
    })


@auth_bp.route("/auth/account", methods=["DELETE"])
@token_required
def delete_account(current_user):
    """删除用户账号，级联删除所有关联数据（宝宝、预约、生长记录、聊天、设备、订阅）"""
    force = request.args.get("force", "false").lower() == "true"

    uid = current_user.id
    baby_count = Baby.query.filter_by(user_id=uid).count()
    appointment_count = Appointment.query.filter_by(user_id=uid).count()
    growth_count = sum(
        GrowthRecord.query.filter(GrowthRecord.baby_id == b.id).count()
        for b in Baby.query.filter_by(user_id=uid).all()
    )
    chat_count = ChatMessage.query.filter_by(user_id=uid).count()
    sub_count = NotificationSubscription.query.filter_by(user_id=uid).count()
    device_count = DeviceToken.query.filter_by(user_id=uid).count()
    total_related = baby_count + appointment_count + growth_count + chat_count + sub_count + device_count

    if total_related > 0 and not force:
        return jsonify({
            "status": "confirm_required",
            "message": (
                f"删除账号将同时清除以下数据：\n"
                f"• {baby_count} 个宝宝（含其生长记录 {growth_count} 条）\n"
                f"• {appointment_count} 条预约记录\n"
                f"• {chat_count} 条聊天记录\n"
                f"• {sub_count} 条提醒订阅\n"
                f"• {device_count} 个登录设备\n"
                f"共计 {total_related} 条数据，此操作不可恢复，是否确认删除？"
            ),
            "data": {
                "babyCount": baby_count,
                "appointmentCount": appointment_count,
                "growthCount": growth_count,
                "chatCount": chat_count,
                "subCount": sub_count,
                "deviceCount": device_count,
                "totalRelated": total_related,
            }
        }), 409

    try:
        db.session.delete(current_user)
        db.session.commit()
        return jsonify({"status": "success", "message": "账号已删除"})
    except Exception as exc:
        db.session.rollback()
        logger.exception("删除账号失败: user_id=%s err=%s", current_user.id, exc)
        return jsonify({"status": "error", "message": "删除账号失败，请稍后重试"}), 500
