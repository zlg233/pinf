"""知识库后台定时解析调度器（复用 APScheduler 模式，单实例串行处理）。"""

from datetime import datetime, timezone
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from utils.kb_pipeline import process_next_document

_SCHEDULER = None


def start_kb_worker(app):
    """按配置启动知识库后台轮询任务；测试环境或未开启时直接跳过。"""
    global _SCHEDULER
    if _SCHEDULER is not None:
        return _SCHEDULER
    if app.config.get("TESTING"):
        return None
    if not app.config.get("KB_WORKER_ENABLED", False):
        app.logger.info("知识库后台解析调度未开启（KB_WORKER_ENABLED=false）")
        return None

    interval_seconds = max(10, int(app.config.get("KB_WORKER_INTERVAL_SECONDS", 60)))
    scheduler = BackgroundScheduler(timezone="UTC")

    def _run_job():
        with app.app_context():
            try:
                process_next_document()
            except Exception:  # noqa: BLE001
                logging.exception("知识库后台解析轮询任务异常")

    scheduler.add_job(
        _run_job,
        trigger="interval",
        seconds=interval_seconds,
        id="kb_pipeline_worker_job",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(timezone.utc),
    )
    scheduler.start()
    _SCHEDULER = scheduler
    app.logger.info("知识库后台解析调度已启动，轮询间隔 %s 秒", interval_seconds)
    return scheduler
