"""安全加固回归测试：SMS/OTP、鉴权边界、限流、重定向校验与异常脱敏。"""

from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from flask_jwt_extended import create_access_token
from werkzeug.security import generate_password_hash

from models import db
from models.appointment import Appointment
from models.device_token import DeviceToken
from models.notification_subscription import NotificationSubscription
from models.user import User
from models.verification_code import VerificationCode
from models.video import Video
from routes.auth import auth_bp
from routes.content import content_bp
from routes.devices import devices_bp
from routes.notifications import notifications_bp
from routes.settings import settings_bp


def _register_all(app):
    for name, bp in [
        ("auth", auth_bp),
        ("content", content_bp),
        ("devices", devices_bp),
        ("notifications", notifications_bp),
        ("settings", settings_bp),
    ]:
        if name not in app.blueprints:
            app.register_blueprint(bp, url_prefix="/api")


def _auth_headers(app, user_id):
    with app.app_context():
        token = create_access_token(identity=str(user_id))
    return {"Authorization": f"Bearer {token}"}


def _create_user(app, phone=None, role="user", password=None, wx_openid=None):
    with app.app_context():
        user = User(
            phone=phone,
            role=role,
            wx_openid=wx_openid,
            password_hash=generate_password_hash(password) if password else None,
        )
        db.session.add(user)
        db.session.commit()
        return user.id


class TestSmsAndOtpSecurity:
    """短信验证码通道、白名单防接管与功能开关测试。"""

    def test_send_code_never_leaks_otp_by_default(self, app, client):
        _register_all(app)
        app.config["ALLOW_DEBUG_SMS_CODE"] = False
        app.config["DEBUG_SMS_PHONE_ALLOWLIST"] = ""
        app.config["SMS_PROVIDER"] = "none"

        res = client.post("/api/auth/phone/code", json={"phone": "13800138001"})
        body = res.get_json()
        assert res.status_code == 503
        assert body["status"] == "error"
        assert "code" not in (body.get("data") or {})

    def test_debug_allowlist_works_for_non_admin_only(self, app, client):
        _register_all(app)
        _create_user(app, phone="13200000001", role="admin")
        app.config["ALLOW_DEBUG_SMS_CODE"] = True
        app.config["DEBUG_SMS_PHONE_ALLOWLIST"] = "13200000000,13200000001"
        app.config["SMS_PROVIDER"] = "none"

        # 普通测试号允许返回调试验证码
        ok_res = client.post("/api/auth/phone/code", json={"phone": "13200000000"})
        ok_body = ok_res.get_json()
        assert ok_res.status_code == 200
        assert len(ok_body["data"]["code"]) == 6

        # 未在白名单的手机号返回 503 且不泄露
        blocked_res = client.post("/api/auth/phone/code", json={"phone": "13900000002"})
        assert blocked_res.status_code == 503
        assert "code" not in (blocked_res.get_json().get("data") or {})

        # 管理员账号即使在白名单内也严禁返回调试验证码
        admin_res = client.post("/api/auth/phone/code", json={"phone": "13200000001"})
        assert admin_res.status_code == 403
        assert "code" not in (admin_res.get_json().get("data") or {})

    def test_aliyun_sms_sends_without_returning_code(self, app, client):
        _register_all(app)
        app.config["SMS_PROVIDER"] = "aliyun"
        app.config["ALIYUN_SMS_ACCESS_KEY_ID"] = "ak-test"
        app.config["ALIYUN_SMS_ACCESS_KEY_SECRET"] = "sk-test"
        app.config["ALIYUN_SMS_SIGN_NAME"] = "萌芽护航"
        app.config["ALIYUN_SMS_TEMPLATE_CODE"] = "SMS_123456"
        app.config["ALLOW_DEBUG_SMS_CODE"] = False

        mock_resp = Mock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"Code": "OK", "Message": "OK", "BizId": "biz-1"}

        with patch("utils.sms_provider.requests.get", return_value=mock_resp) as mock_get:
            res = client.post("/api/auth/phone/code", json={"phone": "13800138002"})

        body = res.get_json()
        assert res.status_code == 200
        assert "code" not in (body.get("data") or {})
        assert mock_get.called

    def test_features_sms_login_auto_enables_with_aliyun_config(self, app, client):
        _register_all(app)
        app.config["FEATURE_SMS_LOGIN"] = False
        app.config["SMS_PROVIDER"] = "none"
        app.config["ALIYUN_SMS_ACCESS_KEY_ID"] = ""
        app.config["ALIYUN_SMS_ACCESS_KEY_SECRET"] = ""
        app.config["ALIYUN_SMS_SIGN_NAME"] = ""
        app.config["ALIYUN_SMS_TEMPLATE_CODE"] = ""

        res1 = client.get("/api/settings/features")
        assert res1.status_code == 200
        assert res1.get_json()["data"]["sms_login"] is False

        # 配齐阿里云参数后无需发版自动亮起 sms_login
        app.config["SMS_PROVIDER"] = "aliyun"
        app.config["ALIYUN_SMS_ACCESS_KEY_ID"] = "ak"
        app.config["ALIYUN_SMS_ACCESS_KEY_SECRET"] = "sk"
        app.config["ALIYUN_SMS_SIGN_NAME"] = "萌芽护航"
        app.config["ALIYUN_SMS_TEMPLATE_CODE"] = "SMS_123"

        res2 = client.get("/api/settings/features")
        assert res2.status_code == 200
        assert res2.get_json()["data"]["sms_login"] is True

    def test_otp_invalidated_after_max_failed_attempts(self, app, client):
        _register_all(app)
        with app.app_context():
            real_code = VerificationCode.create_code("13800138009", valid_minutes=5)

        wrong_code = "000000" if real_code != "000000" else "999999"
        for _ in range(5):
            r = client.post(
                "/api/auth/phone/login",
                json={"phone": "13800138009", "code": wrong_code},
            )
            assert r.status_code == 400

        # 超过 5 次错码后，即使输入正确验证码也必须失效
        final_res = client.post(
            "/api/auth/phone/login",
            json={"phone": "13800138009", "code": real_code},
        )
        assert final_res.status_code == 400


class TestAuthBoundarySecurity:
    """认证、改密与绑定手机号权限边界测试。"""

    def test_bind_miniprogram_phone_requires_jwt_and_ignores_spoofed_openid(self, app, client):
        _register_all(app)
        victim_id = _create_user(app, wx_openid="openid_victim")
        attacker_id = _create_user(app, wx_openid="openid_attacker")

        # 未登录必须 401
        unauth = client.post(
            "/api/auth/wechat/miniprogram/phone",
            json={"code": "phone_code", "openid": "openid_victim"},
        )
        assert unauth.status_code == 401

        # 登录后即使伪造他人 openid，也只会绑定到当前 JWT 用户自身
        with patch("routes.auth.get_mp_access_token", return_value="tok"), patch(
            "routes.auth.requests.post"
        ) as mock_post:
            mock_post.return_value.json.return_value = {
                "errcode": 0,
                "phone_info": {"purePhoneNumber": "13800138011"},
            }
            res = client.post(
                "/api/auth/wechat/miniprogram/phone",
                json={"code": "phone_code", "openid": "openid_victim"},
                headers=_auth_headers(app, attacker_id),
            )
        assert res.status_code == 200
        with app.app_context():
            assert db.session.get(User, victim_id).phone is None
            assert db.session.get(User, attacker_id).phone == "13800138011"

    def test_bind_miniprogram_phone_conflict_returns_409(self, app, client):
        _register_all(app)
        _create_user(app, phone="13800138012")
        uid = _create_user(app, wx_openid="openid_dup")

        with patch("routes.auth.get_mp_access_token", return_value="tok"), patch(
            "routes.auth.requests.post"
        ) as mock_post:
            mock_post.return_value.json.return_value = {
                "errcode": 0,
                "phone_info": {"purePhoneNumber": "13800138012"},
            }
            res = client.post(
                "/api/auth/wechat/miniprogram/phone",
                json={"code": "phone_code"},
                headers=_auth_headers(app, uid),
            )
        assert res.status_code == 409

    def test_password_login_does_not_enumerate_phone_existence(self, app, client):
        _register_all(app)
        _create_user(app, phone="13800138021", password=None)
        _create_user(app, phone="13800138022", password="Password1")

        r1 = client.post(
            "/api/auth/password/login",
            json={"phone": "13800138099", "password": "WrongPass1"},
        )
        r2 = client.post(
            "/api/auth/password/login",
            json={"phone": "13800138021", "password": "WrongPass1"},
        )
        r3 = client.post(
            "/api/auth/password/login",
            json={"phone": "13800138022", "password": "WrongPass1"},
        )
        assert r1.status_code == r2.status_code == r3.status_code == 400
        assert r1.get_json()["message"] == r2.get_json()["message"] == r3.get_json()["message"]

    def test_setup_password_requires_old_password_when_already_set(self, app, client):
        _register_all(app)
        uid = _create_user(app, phone="13800138023", password="OldPassword1")
        headers = _auth_headers(app, uid)

        # 未提供旧密码必须拒绝
        r_missing = client.post(
            "/api/auth/password/setup",
            json={"password": "NewPassword2"},
            headers=headers,
        )
        assert r_missing.status_code == 400

        # 旧密码错误必须拒绝
        r_wrong = client.post(
            "/api/auth/password/setup",
            json={"old_password": "WrongOld1", "password": "NewPassword2"},
            headers=headers,
        )
        assert r_wrong.status_code == 400

        # 旧密码正确则允许修改
        r_ok = client.post(
            "/api/auth/password/setup",
            json={"old_password": "OldPassword1", "password": "NewPassword2"},
            headers=headers,
        )
        assert r_ok.status_code == 200


class TestAuthorizationAndIntegrity:
    """管理员越权防护、设备与订阅 openid 归属、视频跳转安全、错误脱敏。"""

    def test_wechat_sync_and_notification_send_require_admin(self, app, client):
        _register_all(app)
        user_id = _create_user(app, phone="13800138031", role="user")
        user_headers = _auth_headers(app, user_id)

        assert client.get("/api/content/wechat/publications", headers=user_headers).status_code == 403
        assert client.get("/api/content/wechat/article?article_id=1", headers=user_headers).status_code == 403
        assert client.post("/api/content/wechat/sync", headers=user_headers).status_code == 403

        # 订阅推送触发接口未登录 401、普通用户 403
        assert client.post("/api/notifications/send/miniprogram", json={"subscription_id": 1}).status_code == 401
        assert (
            client.post(
                "/api/notifications/send/miniprogram",
                json={"subscription_id": 1},
                headers=user_headers,
            ).status_code
            == 403
        )

    def test_miniprogram_subscribe_uses_current_user_openid_not_client_input(self, app, client):
        _register_all(app)
        uid = _create_user(app, phone="13800138032", wx_openid="real_user_openid")
        with app.app_context():
            apt = Appointment(
                user_id=uid,
                clinic="医院",
                department="儿保科",
                scheduled_at=datetime.utcnow() + timedelta(days=2),
                status="pending",
            )
            db.session.add(apt)
            db.session.commit()
            apt_id = apt.id

        res = client.post(
            "/api/notifications/subscribe/miniprogram",
            json={
                "appointment_id": apt_id,
                "openid": "spoofed_other_openid",
                "remind_time": (datetime.utcnow() + timedelta(days=1)).isoformat(),
            },
            headers=_auth_headers(app, uid),
        )
        assert res.status_code == 200
        assert res.get_json()["data"]["token"] == "real_user_openid"

    def test_device_token_cannot_be_hijacked_across_users(self, app, client):
        _register_all(app)
        owner_id = _create_user(app, phone="13800138033")
        other_id = _create_user(app, phone="13800138034")
        with app.app_context():
            db.session.add(DeviceToken(user_id=owner_id, token="ExponentPushToken[secret]", platform="ios"))
            db.session.commit()

        res = client.post(
            "/api/devices",
            json={"token": "ExponentPushToken[secret]", "platform": "ios"},
            headers=_auth_headers(app, other_id),
        )
        assert res.status_code == 409
        with app.app_context():
            tok = DeviceToken.query.filter_by(token="ExponentPushToken[secret]").first()
            assert tok.user_id == owner_id

    def test_watch_video_blocks_untrusted_url_and_escapes_valid_url(self, app, client):
        _register_all(app)
        with app.app_context():
            bad_v = Video(title="恶意链接", down_url="javascript:alert(1)")
            evil_host = Video(title="外链", down_url="https://evil.example.com/v.mp4")
            good_v = Video(
                title="正常微信视频",
                down_url="https://mp.weixin.qq.com/mp/video?vid=1&tag='quote'",
            )
            db.session.add_all([bad_v, evil_host, good_v])
            db.session.commit()
            bad_id, evil_id, good_id = bad_v.id, evil_host.id, good_v.id

        assert client.get(f"/api/content/videos/{bad_id}/watch").status_code == 400
        assert client.get(f"/api/content/videos/{evil_id}/watch").status_code == 400

        ok_res = client.get(f"/api/content/videos/{good_id}/watch")
        assert ok_res.status_code == 200
        html = ok_res.get_data(as_text=True)
        # 使用 JSON 序列化确保不会发生单引号逃逸
        assert '"https://mp.weixin.qq.com/mp/video?vid=1&tag=\'quote\'"' in html

    def test_auth_error_message_does_not_leak_internal_exception(self, app, client):
        _register_all(app)
        res = client.get(
            "/api/devices",
            headers={"Authorization": "Bearer not-a-valid-jwt"},
        )
        assert res.status_code == 401
        msg = res.get_json()["message"]
        assert "Not enough segments" not in msg
        assert "认证失败" in msg

    def test_rate_limit_blocks_excessive_password_login_attempts(self, app, client):
        _register_all(app)
        from utils.rate_limit import clear_rate_limits

        clear_rate_limits()
        app.config["RATE_LIMIT_ENABLED"] = True
        app.config["RATE_LIMIT_AUTH_MAX_ATTEMPTS"] = 3
        app.config["RATE_LIMIT_AUTH_WINDOW_SECONDS"] = 60

        for _ in range(3):
            r = client.post(
                "/api/auth/password/login",
                json={"phone": "13800138088", "password": "WrongPass1"},
            )
            assert r.status_code == 400

        blocked = client.post(
            "/api/auth/password/login",
            json={"phone": "13800138088", "password": "WrongPass1"},
        )
        assert blocked.status_code == 429
