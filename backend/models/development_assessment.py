from datetime import datetime

from . import db


class DevelopmentAssessment(db.Model):
    """发育评估记录。

    对应分工文档里「发育风险」的四条线：大运动、精细运动、语言、社会互动，
    外加一条「异常症状」（呼吸异常、发绀、抽搐、意识异常、持续拒奶）。

    这里只存「评估结论」，不存量表原始分：量表由康复/儿保端在门诊做，
    系统拿到的通常是「某项是否偏离」。是否偏离的判定标准由专业方给出，
    我们不做二次推断，避免把量表算法猜错。
    """

    __tablename__ = "development_assessments"

    id = db.Column(db.Integer, primary_key=True)
    baby_id = db.Column(db.Integer, db.ForeignKey("babies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    assessed_at = db.Column(db.DateTime, nullable=False, index=True)

    # 评估时的矫正月龄，便于回溯「当时按几月龄标准判的」
    corrected_age_months = db.Column(db.Float, nullable=True)

    motor_delay = db.Column(db.Boolean, default=False, nullable=False)        # 大运动
    fine_motor_delay = db.Column(db.Boolean, default=False, nullable=False)   # 精细运动
    language_delay = db.Column(db.Boolean, default=False, nullable=False)     # 语言
    social_delay = db.Column(db.Boolean, default=False, nullable=False)       # 社会互动
    abnormal_signs = db.Column(db.Boolean, default=False, nullable=False)     # 异常症状

    assessed_by = db.Column(db.String(50), nullable=True)   # 评估人/角色
    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.Index("ix_development_baby_time", "baby_id", "assessed_at"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "babyId": self.baby_id,
            "assessedAt": self.assessed_at.isoformat() if self.assessed_at else None,
            "correctedAgeMonths": self.corrected_age_months,
            "motorDelay": bool(self.motor_delay),
            "fineMotorDelay": bool(self.fine_motor_delay),
            "languageDelay": bool(self.language_delay),
            "socialDelay": bool(self.social_delay),
            "abnormalSigns": bool(self.abnormal_signs),
            "assessedBy": self.assessed_by,
            "note": self.note,
            "createdAt": self.created_at.isoformat() if self.created_at else None,
        }
