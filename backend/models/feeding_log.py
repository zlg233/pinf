from datetime import datetime

from . import db


class FeedingLog(db.Model):
    """每日喂养日记。

    字段直接对应分工文档里的「喂养风险」特征清单：喂养困难、拒奶、呛奶、
    呕吐、奶量异常、喂养与生长不匹配。前四项由家长/护理端勾选，「奶量与生长
    不匹配」不在这里存，而是由评估服务用「实际每公斤日奶量 vs 同龄期望」现算，
    避免多存一份会漂移的判断结果。

    按「天」记录而不是按「次」：家长一天喂 8~12 次，逐次录入留存率很低，
    而预警需要的恰好是「连续几天喂养困难」「近 7 天奶量趋势」这类日粒度指标。
    """

    __tablename__ = "feeding_logs"

    id = db.Column(db.Integer, primary_key=True)
    baby_id = db.Column(db.Integer, db.ForeignKey("babies.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    record_date = db.Column(db.Date, nullable=False, index=True)

    feed_type = db.Column(db.String(20), nullable=True)      # breast / formula / mixed
    total_volume_ml = db.Column(db.Float, nullable=True)     # 当日总奶量
    feed_count = db.Column(db.Integer, nullable=True)        # 当日喂养次数
    breast_duration_min = db.Column(db.Integer, nullable=True)  # 母乳累计时长

    refusal = db.Column(db.Boolean, default=False, nullable=False)      # 拒奶
    choking = db.Column(db.Boolean, default=False, nullable=False)      # 呛奶
    vomiting_count = db.Column(db.Integer, default=0, nullable=False)   # 呕吐次数
    poor_feeding = db.Column(db.Boolean, default=False, nullable=False) # 喂养困难

    note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("baby_id", "record_date", name="uq_feeding_baby_date"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "babyId": self.baby_id,
            "recordDate": self.record_date.isoformat() if self.record_date else None,
            "feedType": self.feed_type,
            "totalVolumeMl": self.total_volume_ml,
            "feedCount": self.feed_count,
            "breastDurationMin": self.breast_duration_min,
            "refusal": bool(self.refusal),
            "choking": bool(self.choking),
            "vomitingCount": self.vomiting_count or 0,
            "poorFeeding": bool(self.poor_feeding),
            "note": self.note,
            "createdAt": self.created_at.isoformat() if self.created_at else None,
        }
