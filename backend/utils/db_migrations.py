import logging
from sqlalchemy import text

from models.kb import KB_TABLES


def _create_kb_tables(db):
    # Startup leaves these tables to this transaction. A name collision must
    # roll back the ledger rather than silently accept an unverified schema.
    connection = db.session.connection()
    connection.exec_driver_sql("SET LOCAL lock_timeout = '3s'")
    db.metadata.create_all(bind=connection, tables=KB_TABLES, checkfirst=False)


_MIGRATIONS = [
    {
        "id": "2026_11_03_add_content_normalized_to_articles",
        "sql": "ALTER TABLE articles ADD COLUMN IF NOT EXISTS content_normalized TEXT",
    },
    {
        "id": "2026_10_28_add_category_to_videos",
        "sql": "ALTER TABLE videos ADD COLUMN IF NOT EXISTS category VARCHAR(50)",
    },
    {
        "id": "2026_10_28_index_videos_category",
        "sql": "CREATE INDEX IF NOT EXISTS idx_videos_category ON videos(category)",
    },
    {
        "id": "2026_10_28_create_rag_chunks",
        "sql": (
            "CREATE TABLE IF NOT EXISTS rag_chunks ("
            "id TEXT PRIMARY KEY,"
            "content TEXT NOT NULL,"
            "parent_content TEXT,"
            "embedding BYTEA NOT NULL,"
            "meta JSONB NOT NULL DEFAULT '{}'::jsonb,"
            "model_id TEXT NOT NULL,"
            "review_status TEXT NOT NULL DEFAULT 'approved' CHECK (review_status = 'approved'),"
            "reviewed_by TEXT NOT NULL,"
            "reviewed_at DATE NOT NULL,"
            "imported_at TIMESTAMPTZ NOT NULL DEFAULT now()"
            ")"
        ),
    },
    {
        "id": "2024_11_02_add_password_hash_to_users",
        "sql": "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)",
    },
    {
        "id": "2024_11_03_add_gender_to_babies",
        "sql": "ALTER TABLE babies ADD COLUMN IF NOT EXISTS gender VARCHAR(4)",
    },
    {
        "id": "2026_02_10_add_name_to_users",
        "sql": "ALTER TABLE users ADD COLUMN IF NOT EXISTS name VARCHAR(50)",
    },
    {
        "id": "2026_02_11_add_source_url_to_articles",
        "sql": "ALTER TABLE articles ADD COLUMN IF NOT EXISTS source_url VARCHAR(1000)",
    },
    {
        "id": "2026_02_11_cleanup_seed_articles",
        "sql": (
            "DELETE FROM articles WHERE cover_url IN ("
            "'https://images.unsplash.com/photo-1484980972926-edee96e0960d?auto=format&fit=crop&w=800&q=80',"
            "'https://images.unsplash.com/photo-1519689680058-324335c77eba?auto=format&fit=crop&w=800&q=80',"
            "'https://images.unsplash.com/photo-1504151932400-72d4384f04b3?auto=format&fit=crop&w=800&q=80'"
            ") AND ("
            "title LIKE '%Fenton%' OR "
            "title LIKE '%WHO%' OR "
            "title LIKE '%喂养%' OR "
            "title LIKE '%复诊%' OR "
            "title LIKE '%鍠傚吇%' OR "
            "title LIKE '%澶嶈瘖%' OR "
            "author IN ('张医生', '李医生', '护理团队', '寮犲尰鐢?', '鏉庡尰鐢?', '鎶ょ悊鍥㈤槦')"
            ")"
        ),
    },
    {
        "id": "2026_02_11_add_wechat_article_id_to_articles",
        "sql": "ALTER TABLE articles ADD COLUMN IF NOT EXISTS wechat_article_id VARCHAR(128)",
    },
    {
        "id": "2026_02_11_add_index_for_wechat_article_id",
        "sql": "CREATE INDEX IF NOT EXISTS idx_articles_wechat_article_id ON articles(wechat_article_id)",
    },
    {
        "id": "2026_02_15_add_notification_subscriptions",
        "sql": (
            "CREATE TABLE IF NOT EXISTS notification_subscriptions ("
            "id SERIAL PRIMARY KEY,"
            "user_id INTEGER NOT NULL,"
            "appointment_id INTEGER,"
            "channel VARCHAR(32) NOT NULL DEFAULT 'push',"
            "token VARCHAR(512),"
            "remind_time TIMESTAMP WITHOUT TIME ZONE NOT NULL,"
            "status VARCHAR(20) NOT NULL DEFAULT 'pending',"
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            "sent_at TIMESTAMP,"
            "FOREIGN KEY (user_id) REFERENCES users(id),"
            "FOREIGN KEY (appointment_id) REFERENCES appointments(id)"
            ")"
        ),
    },
    {
        "id": "2026_02_15_add_device_tokens",
        "sql": (
            "CREATE TABLE IF NOT EXISTS device_tokens ("
            "id SERIAL PRIMARY KEY,"
            "user_id INTEGER NOT NULL,"
            "token VARCHAR(512) NOT NULL UNIQUE,"
            "platform VARCHAR(32),"
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            "last_seen_at TIMESTAMP,"
            "FOREIGN KEY (user_id) REFERENCES users(id)"
            ")"
        ),
    },
    {
        "id": "2026_02_12_drop_videos_table",
        "sql": "DROP TABLE IF EXISTS videos",
    },
    {
        "id": "2026_03_11_add_retry_count_to_notification_subscriptions",
        "sql": "ALTER TABLE notification_subscriptions ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0",
    },
    {
        "id": "2026_03_11_add_max_retries_to_notification_subscriptions",
        "sql": "ALTER TABLE notification_subscriptions ADD COLUMN IF NOT EXISTS max_retries INTEGER NOT NULL DEFAULT 4",
    },
    {
        "id": "2026_03_11_add_next_retry_interval_to_notification_subscriptions",
        "sql": "ALTER TABLE notification_subscriptions ADD COLUMN IF NOT EXISTS next_retry_interval INTEGER",
    },
    {
        "id": "2026_03_11_add_status_remind_time_index",
        "sql": "CREATE INDEX IF NOT EXISTS idx_notification_subscriptions_status_remind_time ON notification_subscriptions(status, remind_time)",
    },
    {
        "id": "2026_05_07_add_wx_openid_index",
        "sql": "CREATE INDEX IF NOT EXISTS idx_users_wx_openid ON users(wx_openid)",
    },
    {
        "id": "2026_03_11_add_notification_trigger",
        "sql": (
            "CREATE OR REPLACE FUNCTION notification_ready_trigger() "
            "RETURNS TRIGGER AS $$ "
            "BEGIN "
            "  IF NEW.status = 'pending' AND NEW.remind_time <= NOW() THEN "
            "    PERFORM pg_notify('notification_ready', NEW.id::TEXT); "
            "  END IF; "
            "  RETURN NEW; "
            "END; "
            "$$ LANGUAGE plpgsql; "
            "DROP TRIGGER IF EXISTS notification_ready_trigger ON notification_subscriptions; "
            "CREATE TRIGGER notification_ready_trigger "
            "  AFTER INSERT OR UPDATE ON notification_subscriptions "
            "  FOR EACH ROW "
            "  WHEN (NEW.status = 'pending' AND NEW.remind_time <= NOW()) "
            "  EXECUTE FUNCTION notification_ready_trigger();"
        ),
    },
    {
        "id": "2026_05_14_add_baby_id_to_notification_subscriptions",
        "sql": "ALTER TABLE notification_subscriptions ADD COLUMN IF NOT EXISTS baby_id INTEGER REFERENCES babies(id)",
    },
    {
        "id": "2026_05_14_backfill_baby_id_for_notification_subscriptions",
        "sql": (
            "UPDATE notification_subscriptions ns "
            "SET baby_id = a.baby_id "
            "FROM appointments a "
            "WHERE ns.appointment_id = a.id "
            "AND ns.baby_id IS NULL"
        ),
    },
    {
        "id": "2026_05_14_add_baby_id_index_to_notification_subscriptions",
        "sql": "CREATE INDEX IF NOT EXISTS idx_notification_subscriptions_baby_id ON notification_subscriptions(baby_id)",
    },
    {"id": "2026_11_27_create_kb_tables", "apply": _create_kb_tables},
    {
        "id": "2026_12_07_add_sources_to_chat_messages",
        "sql": "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS sources JSONB",
    },
    {
        "id": "2026_12_07_create_baby_care_profiles",
        "sql": (
            "CREATE TABLE IF NOT EXISTS baby_care_profiles ("
            "id SERIAL PRIMARY KEY,"
            "baby_id INTEGER NOT NULL UNIQUE REFERENCES babies(id) ON DELETE CASCADE,"
            "birth_weight_g INTEGER,"
            "birth_length_cm DOUBLE PRECISION,"
            "birth_head_cm DOUBLE PRECISION,"
            "discharge_date DATE,"
            "discharge_weight_g INTEGER,"
            "nutrition_risk_level VARCHAR(20),"
            "feeding_mode VARCHAR(40),"
            "fortification_plan VARCHAR(40),"
            "complications JSONB NOT NULL DEFAULT '[]'::jsonb,"
            "capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,"
            "consecutive_normal_assessments INTEGER NOT NULL DEFAULT 0,"
            "note TEXT,"
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
            ")"
        ),
    },
    {
        "id": "2026_12_07_create_care_plans",
        "sql": (
            "CREATE TABLE IF NOT EXISTS care_plans ("
            "id SERIAL PRIMARY KEY,"
            "user_id INTEGER NOT NULL REFERENCES users(id),"
            "subject_type VARCHAR(20) NOT NULL DEFAULT 'baby',"
            "subject_id INTEGER NOT NULL,"
            "stage_code VARCHAR(20) NOT NULL,"
            "risk_level VARCHAR(20) NOT NULL DEFAULT 'green',"
            "nutrition_risk_category VARCHAR(20),"
            "pause_routine_plan BOOLEAN NOT NULL DEFAULT FALSE,"
            "ai_generated BOOLEAN NOT NULL DEFAULT FALSE,"
            "input_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,"
            "plan_content JSONB NOT NULL DEFAULT '{}'::jsonb,"
            "review_due_at TIMESTAMP,"
            "is_active BOOLEAN NOT NULL DEFAULT TRUE,"
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
            ")"
        ),
    },
    {
        "id": "2026_12_07_index_care_plans_subject_active",
        "sql": "CREATE INDEX IF NOT EXISTS ix_care_plans_subject_active ON care_plans(subject_type, subject_id, is_active)",
    },
    {
        "id": "2026_12_07_create_care_task_logs",
        "sql": (
            "CREATE TABLE IF NOT EXISTS care_task_logs ("
            "id SERIAL PRIMARY KEY,"
            "plan_id INTEGER NOT NULL REFERENCES care_plans(id) ON DELETE CASCADE,"
            "user_id INTEGER NOT NULL REFERENCES users(id),"
            "task_code VARCHAR(50) NOT NULL,"
            "period_key VARCHAR(20) NOT NULL,"
            "completed BOOLEAN NOT NULL DEFAULT TRUE,"
            "record_value VARCHAR(500),"
            "completed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            "CONSTRAINT uq_care_task_plan_code_period UNIQUE (plan_id, task_code, period_key)"
            ")"
        ),
    },
    {
        "id": "2026_12_09_add_attempts_to_verification_codes",
        "sql": "ALTER TABLE verification_codes ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0",
    },
    {
        "id": "2026_12_09_create_feeding_logs",
        "sql": (
            "CREATE TABLE IF NOT EXISTS feeding_logs ("
            "id SERIAL PRIMARY KEY,"
            "baby_id INTEGER NOT NULL,"
            "user_id INTEGER NOT NULL,"
            "record_date DATE NOT NULL,"
            "feed_type VARCHAR(20),"
            "total_volume_ml DOUBLE PRECISION,"
            "feed_count INTEGER,"
            "breast_duration_min INTEGER,"
            "refusal BOOLEAN NOT NULL DEFAULT FALSE,"
            "choking BOOLEAN NOT NULL DEFAULT FALSE,"
            "vomiting_count INTEGER NOT NULL DEFAULT 0,"
            "poor_feeding BOOLEAN NOT NULL DEFAULT FALSE,"
            "note TEXT,"
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            "FOREIGN KEY (baby_id) REFERENCES babies(id) ON DELETE CASCADE,"
            "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
            ")"
        ),
    },
    {
        "id": "2026_12_09_index_feeding_logs_baby_date",
        "sql": "CREATE INDEX IF NOT EXISTS ix_feeding_baby_date ON feeding_logs(baby_id, record_date)",
    },
    {
        "id": "2026_12_09_create_development_assessments",
        "sql": (
            "CREATE TABLE IF NOT EXISTS development_assessments ("
            "id SERIAL PRIMARY KEY,"
            "baby_id INTEGER NOT NULL,"
            "user_id INTEGER NOT NULL,"
            "assessed_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,"
            "corrected_age_months DOUBLE PRECISION,"
            "motor_delay BOOLEAN NOT NULL DEFAULT FALSE,"
            "fine_motor_delay BOOLEAN NOT NULL DEFAULT FALSE,"
            "language_delay BOOLEAN NOT NULL DEFAULT FALSE,"
            "social_delay BOOLEAN NOT NULL DEFAULT FALSE,"
            "abnormal_signs BOOLEAN NOT NULL DEFAULT FALSE,"
            "assessed_by VARCHAR(50),"
            "note TEXT,"
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
            "FOREIGN KEY (baby_id) REFERENCES babies(id) ON DELETE CASCADE,"
            "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"
            ")"
        ),
    },
    {
        "id": "2026_12_09_index_development_baby_time",
        "sql": "CREATE INDEX IF NOT EXISTS ix_development_baby_time ON development_assessments(baby_id, assessed_at)",
    },
    {
        "id": "2026_12_16_dedup_feeding_logs",
        "sql": (
            "DELETE FROM feeding_logs "
            "WHERE id NOT IN ("
            "SELECT MAX(id) FROM feeding_logs GROUP BY baby_id, record_date"
            ")"
        ),
    },
    {
        "id": "2026_12_16_unique_feeding_baby_date",
        "sql": "CREATE UNIQUE INDEX IF NOT EXISTS uq_feeding_baby_date ON feeding_logs(baby_id, record_date)",
    },
]


def run_migrations(db):
    """运行轻量级数据库迁移，避免手动执行。"""
    try:
        db.session.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "id VARCHAR(200) PRIMARY KEY,"
            "applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
            ")"
        ))
        applied_rows = db.session.execute(text("SELECT id FROM schema_migrations")).fetchall()
        applied = {row[0] for row in applied_rows}

        for migration in _MIGRATIONS:
            if migration["id"] in applied:
                continue
            if "apply" in migration:
                migration["apply"](db)
            else:
                db.session.execute(text(migration["sql"]))
            db.session.execute(
                text("INSERT INTO schema_migrations (id) VALUES (:id)"),
                {"id": migration["id"]},
            )
            # 立即将已应用的 migration id 加入集合，避免本次循环中重复处理相同 id
            applied.add(migration["id"])

        db.session.commit()
    except Exception as exc:  # pragma: no cover - 启动时兜底
        db.session.rollback()
        logging.exception("数据库迁移执行失败: %s", exc)
        raise
