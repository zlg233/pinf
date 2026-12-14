import json
import time
import logging

from flask import Blueprint, jsonify, request
from sqlalchemy import or_

from models.content import Article
from models.video import Video
from utils.auth import admin_required, token_required
from utils.wechat_official import (
    WechatOfficialError,
    get_article_by_id,
    get_publication_records,
)
from utils.wechat_content_sync import sync_wechat_articles
from utils.wechat_video_play_url import resolve_video_play_url, sanitize_watch_redirect_url

content_bp = Blueprint("content", __name__)
logger = logging.getLogger(__name__)

# 文章/视频数据量小（数十条），直接读数据库耗时 <5ms；
# 关闭单进程内存缓存，避免后台同步 / 其它 worker 更新后返回长达 1 小时的陈旧数据。
_CACHE_TTL_SECONDS = 0
_CACHE = {}


def _cache_get(key):
    if _CACHE_TTL_SECONDS <= 0:
        return None
    entry = _CACHE.get(key)
    if not entry:
        return None
    cached_at, payload = entry
    if time.time() - cached_at > _CACHE_TTL_SECONDS:
        _CACHE.pop(key, None)
        return None
    return payload


def _cache_set(key, payload):
    if _CACHE_TTL_SECONDS <= 0:
        return
    _CACHE[key] = (time.time(), payload)


def clear_content_cache():
    """清空文章/视频列表内存缓存（同步或修改分类后立即可见）。"""
    _CACHE.clear()


def _normalize_page(value, default=1, minimum=1):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    if parsed < minimum:
        return minimum
    return parsed


def _normalize_per_page(value, default=10, minimum=1, maximum=50):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    if parsed < minimum:
        return minimum
    if parsed > maximum:
        return maximum
    return parsed


def _paginate(query, page, per_page):
    pager = query.paginate(page=page, per_page=per_page, error_out=False)
    return {
        "items": [item.to_dict() for item in pager.items],
        "pagination": {
            "page": page,
            "perPage": per_page,
            "total": pager.total,
            "pages": pager.pages,
            "hasNext": pager.has_next,
            "hasPrev": pager.has_prev,
        },
    }


@content_bp.route("/content/articles", methods=["GET"])
@token_required
def get_articles(current_user):
    page = _normalize_page(request.args.get("page"), 1)
    per_page = _normalize_per_page(request.args.get("per_page"), 10)
    search = (request.args.get("search") or "").strip()
    category = (request.args.get("category") or "").strip() or None
    logger.info(
        "课堂文章列表请求: user_id=%s, page=%s, per_page=%s, search=%s, category=%s",
        getattr(current_user, "id", "unknown"),
        page,
        per_page,
        search or "-",
        category or "-",
    )

    cache_key = f"articles:{page}:{per_page}:{search}:{category}"
    cached = _cache_get(cache_key)
    if cached:
        logger.info("课堂文章列表命中缓存: key=%s", cache_key)
        return jsonify(cached)

    query = Article.query
    if search:
        query = query.filter(or_(Article.title.ilike(f"%{search}%"), Article.content.ilike(f"%{search}%")))
    if category:
        query = query.filter_by(category=category)
    query = query.order_by(Article.publish_date.desc(), Article.id.desc())

    result = _paginate(query, page, per_page)
    payload = {"status": "success", "data": result["items"], "pagination": result["pagination"]}
    _cache_set(cache_key, payload)
    logger.info("课堂文章列表返回: total=%s, page=%s", result["pagination"]["total"], page)
    return jsonify(payload)


@content_bp.route("/content/articles/<int:article_id>", methods=["GET"])
@token_required
def get_article_detail(current_user, article_id):
    article = Article.query.get(article_id)
    if not article:
        return jsonify({"status": "error", "message": "文章不存在"}), 404
    return jsonify({"status": "success", "data": article.to_dict()})


@content_bp.route("/content/wechat/publications", methods=["GET"])
@admin_required
def get_wechat_publications(current_user):
    offset = _normalize_page(request.args.get("offset"), default=0, minimum=0)
    count = _normalize_per_page(request.args.get("count"), default=10, minimum=1, maximum=20)
    no_content = request.args.get("no_content", "1")
    logger.info(
        "公众号发布记录请求: user_id=%s, offset=%s, count=%s, no_content=%s",
        getattr(current_user, "id", "unknown"),
        offset,
        count,
        no_content,
    )
    try:
        payload = get_publication_records(offset=offset, count=count, no_content=int(no_content))
    except (ValueError, TypeError):
        return jsonify({"status": "error", "message": "no_content 参数必须为 0 或 1"}), 400
    except WechatOfficialError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    return jsonify({
        "status": "success",
        "message": "公众号发布记录获取成功",
        "data": payload,
    })


@content_bp.route("/content/wechat/article", methods=["GET"])
@admin_required
def get_wechat_article(current_user):
    article_id = (request.args.get("article_id") or "").strip()
    if not article_id:
        return jsonify({"status": "error", "message": "article_id 不能为空"}), 400

    logger.info(
        "公众号文章详情请求: user_id=%s, article_id=%s",
        getattr(current_user, "id", "unknown"),
        article_id,
    )
    try:
        payload = get_article_by_id(article_id)
    except WechatOfficialError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    return jsonify({
        "status": "success",
        "message": "公众号文章详情获取成功",
        "data": payload,
    })


@content_bp.route("/content/wechat/sync", methods=["POST"])
@admin_required
def sync_wechat_articles_to_db(current_user):
    def _parse_bool(value):
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        if isinstance(value, (int, float)):
            return int(value) != 0
        text = str(value).strip().lower()
        if text in ("1", "true", "yes", "y", "on"):
            return True
        if text in ("0", "false", "no", "n", "off", ""):
            return False
        raise ValueError("invalid bool")

    data = request.get_json(silent=True) or {}
    max_pages = data.get("max_pages", request.args.get("max_pages", 10))
    count = data.get("count", request.args.get("count", 20))
    retry = data.get("retry", request.args.get("retry", 3))
    force_full = data.get("force_full", request.args.get("force_full", 0))

    try:
        logger.info(
            "触发公众号同步: user_id=%s, max_pages=%s, count=%s, retry=%s, force_full=%s",
            getattr(current_user, "id", "unknown"),
            max_pages,
            count,
            retry,
            force_full,
        )
        result = sync_wechat_articles(
            max_pages=max_pages,
            count=count,
            retry=retry,
            force_full=_parse_bool(force_full),
        )
        clear_content_cache()
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "max_pages/count/retry/force_full 参数格式错误"}), 400
    except WechatOfficialError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400
    except Exception as exc:
        logger.exception("公众号文章同步异常: %s", exc)
        return jsonify({"status": "error", "message": "同步失败，请稍后重试"}), 500

    return jsonify({
        "status": "success",
        "message": "公众号文章同步完成",
        "data": result,
    })


@content_bp.route("/content/videos", methods=["GET"])
@token_required
def get_videos(current_user):
    page = _normalize_page(request.args.get("page"), 1)
    per_page = _normalize_per_page(request.args.get("per_page"), 10)
    search = (request.args.get("search") or "").strip()
    category = (request.args.get("category") or "").strip()
    logger.info(
        "课堂视频列表请求: user_id=%s, page=%s, per_page=%s, search=%s, category=%s",
        getattr(current_user, "id", "unknown"),
        page,
        per_page,
        search or "-",
        category or "-",
    )

    cache_key = f"videos:{page}:{per_page}:{search}:{category}"
    cached = _cache_get(cache_key)
    if cached:
        logger.info("课堂视频列表命中缓存: key=%s", cache_key)
        return jsonify(cached)

    query = Video.query
    if search:
        query = query.filter(
            or_(Video.title.ilike(f"%{search}%"), Video.description.ilike(f"%{search}%"))
        )
    if category:
        query = query.filter(Video.category == category)
    query = query.order_by(Video.created_at.desc(), Video.id.desc())

    result = _paginate(query, page, per_page)
    payload = {"status": "success", "data": result["items"], "pagination": result["pagination"]}
    _cache_set(cache_key, payload)
    logger.info("课堂视频列表返回: total=%s, page=%s", result["pagination"]["total"], page)
    return jsonify(payload)


@content_bp.route("/content/videos/<int:video_id>/watch", methods=["GET"])
def watch_video(video_id):
    """返回一个 HTML 页面，用 JavaScript 重定向到微信视频页。

    WebView 只能加载已白名单的域名（backend.pinf.top），不能直接加载 mp.weixin.qq.com。
    此路由在 backend.pinf.top 域下，页面内用 JavaScript 重定向到微信视频页。
    """
    video = Video.query.get(video_id)
    if not video or not video.down_url:
        return "<h1>视频不存在</h1>", 404

    safe_url = sanitize_watch_redirect_url(video.down_url)
    if not safe_url:
        logger.warning("拦截非白名单视频跳转地址: video_id=%s", video_id)
        return "<h1>视频地址无效</h1>", 400

    safe_url_json = json.dumps(safe_url)

    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0,maximum-scale=1.0,user-scalable=no">
<title>视频播放</title>
<style>
  * {{ margin:0; padding:0; }}
  html, body {{ width:100%; height:100%; background:#000; }}
  .loading {{
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100%;
    color: #fff;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  }}
  .spinner {{
    width: 40px;
    height: 40px;
    border: 3px solid rgba(255,255,255,0.3);
    border-top-color: #fff;
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
    margin-bottom: 16px;
  }}
  @keyframes spin {{
    to {{ transform: rotate(360deg); }}
  }}
</style>
</head>
<body>
  <div class="loading">
    <div class="spinner"></div>
    <div>正在加载视频...</div>
  </div>
  <script>
    // 延迟跳转，确保页面加载完成
    setTimeout(function() {{
      window.location.href = {safe_url_json};
    }}, 100);
  </script>
</body>
</html>"""
    return html, 200, {
        "Content-Type": "text/html; charset=utf-8",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
    }


@content_bp.route("/content/videos/<int:video_id>", methods=["GET"])
@token_required
def get_video_detail(current_user, video_id):
    video = Video.query.get(video_id)
    if not video:
        return jsonify({"status": "error", "message": "视频不存在"}), 404
    data = video.to_dict()
    include_play_url = request.args.get("include_play_url") == "1"
    if include_play_url:
        data["playUrl"] = resolve_video_play_url(video.down_url)
    logger.info(
        "视频详情请求: video_id=%s, media_id=%s, down_url=%s, url=%s",
        video_id,
        video.media_id,
        video.down_url[:200] if video.down_url else None,
        video.url[:200] if video.url else None,
    )
    response = jsonify({"status": "success", "data": data})
    if include_play_url:
        response.headers["Cache-Control"] = "no-store"
    return response
