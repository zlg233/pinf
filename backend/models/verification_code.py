from datetime import datetime, timedelta
import secrets
from . import db


class VerificationCode(db.Model):
    """手机验证码临时存储表（支持阿里云短信通道与受控测试白名单）。"""
    __tablename__ = "verification_codes"

    MAX_VERIFY_ATTEMPTS = 5

    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), nullable=False, index=True)
    code = db.Column(db.String(6), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    is_used = db.Column(db.Boolean, default=False, nullable=False)
    attempts = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @staticmethod
    def generate_code():
        """使用密码学安全随机源生成 6 位验证码。"""
        return "".join(str(secrets.randbelow(10)) for _ in range(6))

    @staticmethod
    def create_code(phone: str, valid_minutes: int = 5):
        """创建新验证码，使旧验证码失效。"""
        VerificationCode.query.filter_by(
            phone=phone,
            is_used=False,
        ).update({"is_used": True})

        code = VerificationCode.generate_code()
        expires_at = datetime.utcnow() + timedelta(minutes=valid_minutes)

        verification = VerificationCode(
            phone=phone,
            code=code,
            expires_at=expires_at,
            attempts=0,
        )
        db.session.add(verification)
        db.session.commit()

        return code

    @staticmethod
    def verify_code(phone: str, code: str) -> bool:
        """校验最新未使用的验证码，连续输错达到上限立即作废。"""
        verification = (
            VerificationCode.query.filter_by(
                phone=phone,
                is_used=False,
            )
            .order_by(VerificationCode.created_at.desc())
            .first()
        )

        if not verification:
            return False

        if verification.expires_at < datetime.utcnow():
            verification.is_used = True
            db.session.commit()
            return False

        if not secrets.compare_digest(str(verification.code), str(code)):
            verification.attempts = (verification.attempts or 0) + 1
            if verification.attempts >= VerificationCode.MAX_VERIFY_ATTEMPTS:
                verification.is_used = True
            db.session.commit()
            return False

        verification.is_used = True
        db.session.commit()
        return True

    def to_dict(self):
        return {
            "id": self.id,
            "phone": self.phone,
            "expiresAt": self.expires_at.isoformat() if self.expires_at else None,
            "isUsed": self.is_used,
            "attempts": self.attempts or 0,
            "createdAt": self.created_at.isoformat() if self.created_at else None,
        }
