import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()


class Config:
    """应用基础配置，依赖 .env 提供敏感信息。"""

    # 基础配置
    SECRET_KEY = os.environ.get("SECRET_KEY", "")

    # 数据库配置（PostgreSQL 推荐）
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # 数据库连接池配置（仅 PostgreSQL 使用 keepalive 相关参数）
    _db_uri = SQLALCHEMY_DATABASE_URI.lower()
    if not _db_uri.startswith(("postgresql://", "postgresql+", "postgres://")):
        raise RuntimeError("DATABASE_URL 必须使用 PostgreSQL 连接串（postgresql://...）")
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    if _db_uri.startswith(("postgresql://", "postgresql+", "postgres://")):
        SQLALCHEMY_ENGINE_OPTIONS.update({
            "pool_size": int(os.environ.get("DB_POOL_SIZE", "10")),
            "pool_recycle": int(os.environ.get("DB_POOL_RECYCLE", "600")),
            "pool_timeout": int(os.environ.get("DB_POOL_TIMEOUT", "30")),
            "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", "20")),
            "connect_args": {
                "keepalives": int(os.environ.get("DB_KEEPALIVES", "1")),
                "keepalives_idle": int(os.environ.get("DB_KEEPALIVES_IDLE", "30")),
                "keepalives_interval": int(os.environ.get("DB_KEEPALIVES_INTERVAL", "10")),
                "keepalives_count": int(os.environ.get("DB_KEEPALIVES_COUNT", "5")),
            },
        })

    # JWT 配置
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", "")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(days=7)

    # n8n 转发配置
    N8N_WEBHOOK_URL = os.environ.get("N8N_WEBHOOK_URL", "")
    N8N_CARE_PLAN_WEBHOOK_URL = os.environ.get("N8N_CARE_PLAN_WEBHOOK_URL", "")
    N8N_CARE_PLAN_TIMEOUT_SECONDS = int(os.environ.get("N8N_CARE_PLAN_TIMEOUT_SECONDS", "15"))
    N8N_BASIC_AUTH_USER = os.environ.get("N8N_BASIC_AUTH_USER", "")
    N8N_BASIC_AUTH_PASSWORD = os.environ.get("N8N_BASIC_AUTH_PASSWORD", "")
    N8N_TIMEOUT_SECONDS = int(os.environ.get("N8N_TIMEOUT_SECONDS", "120"))

    # 微信公众号配置
    WECHAT_APP_ID = os.environ.get("WECHAT_APP_ID", "")
    WECHAT_APP_SECRET = os.environ.get("WECHAT_APP_SECRET", "")
    # 微信小程序配置
    WECHAT_MP_APPID = os.environ.get("WECHAT_MP_APPID", "")
    WECHAT_MP_SECRET = os.environ.get("WECHAT_MP_SECRET", "")
    WECHAT_API_TIMEOUT = int(os.environ.get("WECHAT_API_TIMEOUT", "10"))
    WECHAT_SYNC_ENABLED = os.environ.get("WECHAT_SYNC_ENABLED", "false").lower() in ("1", "true", "yes")
    WECHAT_SYNC_INTERVAL_MINUTES = int(os.environ.get("WECHAT_SYNC_INTERVAL_MINUTES", "60"))
    WECHAT_SYNC_MAX_PAGES = int(os.environ.get("WECHAT_SYNC_MAX_PAGES", "10"))
    WECHAT_SYNC_PAGE_SIZE = int(os.environ.get("WECHAT_SYNC_PAGE_SIZE", "20"))
    WECHAT_SYNC_RETRY = int(os.environ.get("WECHAT_SYNC_RETRY", "3"))
    WECHAT_ARTICLE_SOURCE = os.environ.get("WECHAT_ARTICLE_SOURCE", "draft")
    WECHAT_SYNC_DELETE_MISSING = os.environ.get("WECHAT_SYNC_DELETE_MISSING", "true").lower() in ("1", "true", "yes")
    # 微信小程序订阅消息模板 ID
    WECHAT_MP_TEMPLATE_APPOINTMENT = os.environ.get("WECHAT_MP_TEMPLATE_APPOINTMENT", "")
    WECHAT_MP_TEMPLATE_GROWTH = os.environ.get("WECHAT_MP_TEMPLATE_GROWTH", "")
    # 通知/订阅调度（用于本地 demo 与后续推送接入）
    NOTIFICATIONS_ENABLED = os.environ.get("NOTIFICATIONS_ENABLED", "false").lower() in ("1", "true", "yes")
    NOTIFICATIONS_SCAN_INTERVAL_MINUTES = int(os.environ.get("NOTIFICATIONS_SCAN_INTERVAL_MINUTES", "60"))
    # 功能开关配置（审核期间可隐藏敏感功能）
    FEATURE_AI_QA = os.environ.get("FEATURE_AI_QA", "true").lower() in ("1", "true", "yes")
    FEATURE_CLASSROOM_VIDEO = os.environ.get("FEATURE_CLASSROOM_VIDEO", "true").lower() in ("1", "true", "yes")
    FEATURE_CLASSROOM_ARTICLE = os.environ.get("FEATURE_CLASSROOM_ARTICLE", "true").lower() in ("1", "true", "yes")
    FEATURE_SMS_LOGIN = os.environ.get("FEATURE_SMS_LOGIN", "false").lower() in ("1", "true", "yes")

    # 短信验证码与阿里云 Dysmsapi 预留配置（配齐 4 项阿里云参数后自动生效并亮起小程序 sms_login）
    SMS_PROVIDER = os.environ.get("SMS_PROVIDER", "auto")
    ALIYUN_SMS_ACCESS_KEY_ID = os.environ.get("ALIYUN_SMS_ACCESS_KEY_ID", "")
    ALIYUN_SMS_ACCESS_KEY_SECRET = os.environ.get("ALIYUN_SMS_ACCESS_KEY_SECRET", "")
    ALIYUN_SMS_SIGN_NAME = os.environ.get("ALIYUN_SMS_SIGN_NAME", "")
    ALIYUN_SMS_TEMPLATE_CODE = os.environ.get("ALIYUN_SMS_TEMPLATE_CODE", "")
    ALIYUN_SMS_ENDPOINT = os.environ.get("ALIYUN_SMS_ENDPOINT", "https://dysmsapi.aliyuncs.com/")
    ALIYUN_SMS_REGION_ID = os.environ.get("ALIYUN_SMS_REGION_ID", "cn-hangzhou")
    ALIYUN_SMS_TIMEOUT_SECONDS = int(os.environ.get("ALIYUN_SMS_TIMEOUT_SECONDS", "10"))
    # 调试验证码显式开关（生产必须为 false；仅白名单内非管理员手机号可用）
    ALLOW_DEBUG_SMS_CODE = os.environ.get("ALLOW_DEBUG_SMS_CODE", "false").lower() in ("1", "true", "yes")
    DEBUG_SMS_PHONE_ALLOWLIST = os.environ.get("DEBUG_SMS_PHONE_ALLOWLIST", "")

    # 轻量级接口限流配置
    RATE_LIMIT_ENABLED = os.environ.get("RATE_LIMIT_ENABLED", "true").lower() in ("1", "true", "yes")
    RATE_LIMIT_SMS_PHONE_MAX = int(os.environ.get("RATE_LIMIT_SMS_PHONE_MAX", "5"))
    RATE_LIMIT_SMS_IP_MAX = int(os.environ.get("RATE_LIMIT_SMS_IP_MAX", "20"))
    RATE_LIMIT_SMS_WINDOW_SECONDS = int(os.environ.get("RATE_LIMIT_SMS_WINDOW_SECONDS", "300"))
    RATE_LIMIT_AUTH_MAX_ATTEMPTS = int(os.environ.get("RATE_LIMIT_AUTH_MAX_ATTEMPTS", "10"))
    RATE_LIMIT_AUTH_WINDOW_SECONDS = int(os.environ.get("RATE_LIMIT_AUTH_WINDOW_SECONDS", "300"))
    RATE_LIMIT_AI_MAX_ATTEMPTS = int(os.environ.get("RATE_LIMIT_AI_MAX_ATTEMPTS", "20"))
    RATE_LIMIT_AI_WINDOW_SECONDS = int(os.environ.get("RATE_LIMIT_AI_WINDOW_SECONDS", "300"))

    # RAG 知识库检索（默认关闭；模型缺失或检索失败会自动降级为普通问答）
    RAG_ENABLED = os.environ.get("RAG_ENABLED", "false").lower() in ("1", "true", "yes")
    RAG_MODEL_DIR = os.environ.get("RAG_MODEL_DIR", "")
    RAG_TOP_K = int(os.environ.get("RAG_TOP_K", "3"))
    RAG_MIN_SCORE = float(os.environ.get("RAG_MIN_SCORE", "0.55"))
    RAG_MAX_CONTEXT_CHARS = int(os.environ.get("RAG_MAX_CONTEXT_CHARS", "900"))
    # 知识库无命中时的补充检索（默认关闭；缺少密钥时自动跳过）
    RAG_WEB_FALLBACK_ENABLED = os.environ.get("RAG_WEB_FALLBACK_ENABLED", "false").lower() in ("1", "true", "yes")
    RAG_WEB_PROVIDER = os.environ.get("RAG_WEB_PROVIDER", "tavily")
    RAG_WEB_API_KEY = os.environ.get("RAG_WEB_API_KEY", "")
    RAG_WEB_TIMEOUT = int(os.environ.get("RAG_WEB_TIMEOUT", "6"))
    RAG_WEB_MAX_RESULTS = int(os.environ.get("RAG_WEB_MAX_RESULTS", "3"))
    RAG_WEB_MAX_CHARS = int(os.environ.get("RAG_WEB_MAX_CHARS", "1200"))

    # 生长监测与智能预警：大模型解读（缺省不配置则自动降级为模板文案）
    # 算法本体不依赖模型，只有「把结论翻译成家长可读的话」这一步会调用
    DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")
    DEEPSEEK_TIMEOUT = float(os.environ.get("DEEPSEEK_TIMEOUT", "25"))


    # 知识库资料暂存目录（原始 PDF/图片/Word 及解析产物）。必须落在持久卷上，否则重建容器即丢原件。
    KB_STORAGE_DIR = os.environ.get("KB_STORAGE_DIR", "/app/kb-storage")
    KB_MAX_UPLOAD_BYTES = int(os.environ.get("KB_MAX_UPLOAD_BYTES", str(30 * 1024 * 1024)))

    # 知识库 MinerU 解析、分块与 AI 初筛流水线
    MINERU_TOKEN = os.environ.get("MINERU_TOKEN", "")
    MINERU_API_BASE = os.environ.get("MINERU_API_BASE", "https://mineru.net")
    MINERU_MODEL_VERSION = os.environ.get("MINERU_MODEL_VERSION", "vlm")
    MINERU_POLL_INTERVAL_SECONDS = int(os.environ.get("MINERU_POLL_INTERVAL_SECONDS", "5"))
    MINERU_POLL_TIMEOUT_SECONDS = int(os.environ.get("MINERU_POLL_TIMEOUT_SECONDS", "600"))
    KB_WORKER_ENABLED = os.environ.get("KB_WORKER_ENABLED", "false").lower() in ("1", "true", "yes")
    KB_WORKER_INTERVAL_SECONDS = int(os.environ.get("KB_WORKER_INTERVAL_SECONDS", "60"))
    KB_DAILY_PAGE_LIMIT = int(os.environ.get("KB_DAILY_PAGE_LIMIT", "500"))
    KB_MONTHLY_COST_LIMIT = float(os.environ.get("KB_MONTHLY_COST_LIMIT", "20.0"))
    KB_CHUNK_MAX_CHARS = int(os.environ.get("KB_CHUNK_MAX_CHARS", "380"))
    KB_SCREEN_WEBHOOK_URL = os.environ.get("KB_SCREEN_WEBHOOK_URL", "")
    KB_SCREEN_TIMEOUT_SECONDS = int(os.environ.get("KB_SCREEN_TIMEOUT_SECONDS", "8"))

    # CORS 配置：逗号分隔白名单，默认仅放行线上自有域名（小程序端不依赖浏览器 CORS）
    _cors_raw = os.environ.get("CORS_ORIGINS", "https://backend.pinf.top").strip()
    CORS_ORIGINS = [origin.strip() for origin in _cors_raw.split(",") if origin.strip()] or ["https://backend.pinf.top"]
