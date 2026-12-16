import logging
import os

from flask import Flask, jsonify
from flask_jwt_extended import JWTManager
from flask_cors import CORS
from sqlalchemy import text

from config import Config
from models import db
from utils.admin_console import register_console_routes
from utils.db_migrations import run_migrations
from utils.wechat_sync_scheduler import start_wechat_sync_scheduler

jwt = JWTManager()
cors = CORS()


def _configure_logging():
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        )
    else:
        root_logger.setLevel(logging.INFO)


def _ensure_required_config(app: Flask):
    missing = []
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        missing.append("DATABASE_URL")
    if not app.config.get("SECRET_KEY"):
        missing.append("SECRET_KEY")
    if not app.config.get("JWT_SECRET_KEY"):
        missing.append("JWT_SECRET_KEY")
    if missing:
        raise RuntimeError(f"缺少必要环境变量: {', '.join(missing)}")


def _health_status(db_error=None):
    """健康检查结果：数据库异常时返回 503，不对外泄露内部异常原文。"""
    if db_error is None:
        return {
            "status": "ok",
            "message": "API服务正常",
            "data": {"database": "ok"},
        }, 200
    return {
        "status": "error",
        "message": "数据库异常",
        "data": {"database": "unavailable"},
    }, 503


def create_app(config_class=Config):
    _configure_logging()
    app = Flask(__name__)
    app.config.from_object(config_class)

    _ensure_required_config(app)

    db.init_app(app)
    jwt.init_app(app)
    cors.init_app(app, origins=app.config.get("CORS_ORIGINS", ["*"]))

    # 注册蓝图（路由）
    from routes.auth import auth_bp
    from routes.baby import baby_bp
    from routes.growth import growth_bp
    from routes.growth_alert import growth_alert_bp
    from routes.growth_context import growth_context_bp
    from routes.content import content_bp
    from routes.admin_content import admin_content_bp
    from routes.appointment import appointment_bp
    from routes.chat import chat_bp
    from routes.notifications import notifications_bp
    from routes.devices import devices_bp
    from routes.settings import settings_bp
    from routes.admin_kb import admin_kb_bp
    from routes.care_plan import care_plan_bp
    from utils.notification_scheduler import start_notification_scheduler
    from utils.notification_listener import start_notification_listener
    from utils.kb_worker import start_kb_worker

    app.register_blueprint(auth_bp, url_prefix="/api")
    app.register_blueprint(baby_bp, url_prefix="/api")
    app.register_blueprint(growth_bp, url_prefix="/api")
    app.register_blueprint(growth_alert_bp, url_prefix="/api")
    app.register_blueprint(growth_context_bp, url_prefix="/api")
    app.register_blueprint(content_bp, url_prefix="/api")
    app.register_blueprint(admin_content_bp, url_prefix="/api")
    app.register_blueprint(appointment_bp, url_prefix="/api")
    app.register_blueprint(chat_bp, url_prefix="/api")
    app.register_blueprint(notifications_bp, url_prefix="/api")
    app.register_blueprint(devices_bp, url_prefix="/api")
    app.register_blueprint(settings_bp, url_prefix="/api")
    app.register_blueprint(care_plan_bp, url_prefix="/api")
    app.register_blueprint(admin_kb_bp, url_prefix="/api/admin/kb")

    with app.app_context():
        if app.config.get("RUN_MIGRATIONS", True):
            from models.kb import KB_TABLES

            # 知识库表和迁移账本必须在同一事务写入。
            legacy_tables = [t for t in db.metadata.sorted_tables if t not in KB_TABLES]
            db.metadata.create_all(bind=db.engine, tables=legacy_tables)
            run_migrations(db)
        else:
            db.create_all()

    start_wechat_sync_scheduler(app)
    start_notification_scheduler(app)
    start_notification_listener(app)
    start_kb_worker(app)

    @app.route("/")
    def index():
        return {"message": "早护通后端API服务正在运行", "status": "success"}

    @app.route("/api/health")
    def health_check():
        db_error = None
        try:
            db.session.execute(text("SELECT 1"))
        except Exception as exc:  # pragma: no cover - 健康检查容错
            db_error = exc
            logging.exception("数据库健康检查失败")
        payload, status_code = _health_status(db_error)
        return jsonify(payload), status_code

    register_console_routes(app)

    return app


if __name__ == "__main__":
    application = create_app()
    host = os.getenv("BACKEND_HOST", "127.0.0.1")
    port = int(os.getenv("BACKEND_PORT", "5010"))
    application.run(host=host, port=port, debug=False)
