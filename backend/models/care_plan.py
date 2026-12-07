"""早产儿专项护理档案、通用个性化护理计划快照与打卡记录模型。

遵循项目三件套规范（model + db_migrations + to_dict），并通过 subject_type ('baby' | 'mother')
天然兼容后续任务 ③「个性化产妇健康/体重管理计划」。
"""

from datetime import datetime
from sqlalchemy.dialects.postgresql import JSONB

from . import db

_JSON_TYPE = db.JSON().with_variant(JSONB(), "postgresql")


class BabyCareProfile(db.Model):
    __tablename__ = "baby_care_profiles"

    id = db.Column(db.Integer, primary_key=True)
    baby_id = db.Column(
        db.Integer,
        db.ForeignKey("babies.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    birth_weight_g = db.Column(db.Integer, nullable=True)
    birth_length_cm = db.Column(db.Float, nullable=True)
    birth_head_cm = db.Column(db.Float, nullable=True)
    discharge_date = db.Column(db.Date, nullable=True)
    discharge_weight_g = db.Column(db.Integer, nullable=True)
    nutrition_risk_level = db.Column(db.String(20), nullable=True)  # high / medium / low (可选人工指定)
    feeding_mode = db.Column(db.String(40), nullable=True)  # breast_milk / fortified_breast_milk / mixed / formula
    fortification_plan = db.Column(db.String(40), nullable=True)  # hmf_full / hmf_half / pdf / none
    complications = db.Column(_JSON_TYPE, nullable=False, default=list)
    capabilities = db.Column(_JSON_TYPE, nullable=False, default=dict)
    consecutive_normal_assessments = db.Column(db.Integer, nullable=False, default=0)
    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "babyId": self.baby_id,
            "birthWeightG": self.birth_weight_g,
            "birthLengthCm": self.birth_length_cm,
            "birthHeadCm": self.birth_head_cm,
            "dischargeDate": self.discharge_date.isoformat() if self.discharge_date else None,
            "dischargeWeightG": self.discharge_weight_g,
            "nutritionRiskLevel": self.nutrition_risk_level,
            "feedingMode": self.feeding_mode,
            "fortificationPlan": self.fortification_plan,
            "complications": self.complications or [],
            "capabilities": self.capabilities or {},
            "consecutiveNormalAssessments": self.consecutive_normal_assessments or 0,
            "note": self.note,
            "createdAt": self.created_at.isoformat() if self.created_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
        }


class CarePlan(db.Model):
    __tablename__ = "care_plans"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    subject_type = db.Column(db.String(20), nullable=False, default="baby")  # baby / mother
    subject_id = db.Column(db.Integer, nullable=False, index=True)
    stage_code = db.Column(db.String(20), nullable=False)  # S1 / S2 / S3 / S4
    risk_level = db.Column(db.String(20), nullable=False, default="green")  # green / orange / red
    nutrition_risk_category = db.Column(db.String(20), nullable=True)  # high / medium / low
    pause_routine_plan = db.Column(db.Boolean, nullable=False, default=False)
    ai_generated = db.Column(db.Boolean, nullable=False, default=False)
    input_snapshot = db.Column(_JSON_TYPE, nullable=False, default=dict)
    plan_content = db.Column(_JSON_TYPE, nullable=False, default=dict)
    review_due_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    task_logs = db.relationship(
        "CareTaskLog", backref="plan", lazy=True, cascade="all, delete-orphan"
    )

    __table_args__ = (
        db.Index("ix_care_plans_subject_active", "subject_type", "subject_id", "is_active"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "userId": self.user_id,
            "subjectType": self.subject_type,
            "subjectId": self.subject_id,
            "stageCode": self.stage_code,
            "riskLevel": self.risk_level,
            "nutritionRiskCategory": self.nutrition_risk_category,
            "pauseRoutinePlan": bool(self.pause_routine_plan),
            "aiGenerated": bool(self.ai_generated),
            "inputSnapshot": self.input_snapshot or {},
            "planContent": self.plan_content or {},
            "reviewDueAt": self.review_due_at.isoformat() if self.review_due_at else None,
            "isActive": bool(self.is_active),
            "createdAt": self.created_at.isoformat() if self.created_at else None,
        }


class CareTaskLog(db.Model):
    __tablename__ = "care_task_logs"

    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(
        db.Integer,
        db.ForeignKey("care_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    task_code = db.Column(db.String(50), nullable=False)
    period_key = db.Column(db.String(20), nullable=False)  # 每日: YYYY-MM-DD, 每周: YYYY-Www
    completed = db.Column(db.Boolean, nullable=False, default=True)
    record_value = db.Column(db.String(500), nullable=True)
    completed_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("plan_id", "task_code", "period_key", name="uq_care_task_plan_code_period"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "planId": self.plan_id,
            "userId": self.user_id,
            "taskCode": self.task_code,
            "periodKey": self.period_key,
            "completed": bool(self.completed),
            "recordValue": self.record_value,
            "completedAt": self.completed_at.isoformat() if self.completed_at else None,
        }
