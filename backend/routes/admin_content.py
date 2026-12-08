"""管理员内容管理接口：查看列表、修改文章/视频的出院状态分类。

范围刻意收窄：
- 只允许改 category，请求里其它字段一律忽略；
- 只走 admin_required，不复用普通用户接口的宽口径；
- 列表支持 search / category / uncategorized，方便补存量资源。
"""

from flask import Blueprint, jsonify, request
from sqlalchemy import or_

from models import db
from models.content import Article
from models.video import Video
from routes.content import clear_content_cache
from utils.auth import admin_required
from utils.content_categories import CONTENT_CATEGORIES, normalize_category
from utils.wechat_content_sync import sync_wechat_all

admin_content_bp = Blueprint("admin_content", __name__)

MAX_PER_PAGE = 50


def _page_args():
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(request.args.get("per_page", 10))
    except (TypeError, ValueError):
        per_page = 10
    per_page = min(max(1, per_page), MAX_PER_PAGE)
    search = (request.args.get("search") or "").strip()
    category = (request.args.get("category") or "").strip()
    uncategorized = (request.args.get("uncategorized") or "") in ("1", "true", "yes")
    return page, per_page, search, category, uncategorized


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


def _apply_filters(query, model, search, category, uncategorized):
    if uncategorized:
        query = query.filter(or_(model.category.is_(None), model.category == ""))
    elif category:
        query = query.filter(model.category == category)
    if search and model is Article:
        query = query.filter(
            or_(Article.title.ilike(f"%{search}%"), Article.content.ilike(f"%{search}%"))
        )
    if search and model is Video:
        query = query.filter(
            or_(Video.title.ilike(f"%{search}%"), Video.description.ilike(f"%{search}%"))
        )
    return query


@admin_content_bp.route("/admin/content/articles", methods=["GET"])
@admin_required
def list_admin_articles(current_user):
    page, per_page, search, category, uncategorized = _page_args()
    query = _apply_filters(Article.query, Article, search, category, uncategorized)
    query = query.order_by(Article.publish_date.desc(), Article.id.desc())
    result = _paginate(query, page, per_page)
    return jsonify(
        {
            "status": "success",
            "data": result["items"],
            "pagination": result["pagination"],
            "categories": list(CONTENT_CATEGORIES),
        }
    )


@admin_content_bp.route("/admin/content/videos", methods=["GET"])
@admin_required
def list_admin_videos(current_user):
    page, per_page, search, category, uncategorized = _page_args()
    query = _apply_filters(Video.query, Video, search, category, uncategorized)
    query = query.order_by(Video.created_at.desc(), Video.id.desc())
    result = _paginate(query, page, per_page)
    return jsonify(
        {
            "status": "success",
            "data": result["items"],
            "pagination": result["pagination"],
            "categories": list(CONTENT_CATEGORIES),
        }
    )


def _update_category(model, item_id):
    item = model.query.get(item_id)
    if not item:
        return jsonify({"status": "error", "message": "内容不存在"}), 404

    data = request.get_json(silent=True) or {}
    # 必须显式带 category 字段：漏传不能等同于"清空"，避免误伤
    if "category" not in data:
        return jsonify({"status": "error", "message": "缺少 category 字段"}), 400

    # 只认 category，其它字段一律忽略
    category, error = normalize_category(data.get("category"))
    if error:
        return jsonify({"status": "error", "message": error}), 400

    item.category = category or None
    db.session.commit()
    clear_content_cache()
    return jsonify({"status": "success", "data": item.to_dict()})


@admin_content_bp.route("/admin/content/articles/<int:article_id>", methods=["PATCH"])
@admin_required
def update_article_category(current_user, article_id):
    return _update_category(Article, article_id)


@admin_content_bp.route("/admin/content/videos/<int:video_id>", methods=["PATCH"])
@admin_required
def update_video_category(current_user, video_id):
    return _update_category(Video, video_id)


def _format_sync_message(summary):
    parts = []
    errors = []
    articles = summary.get("articles")
    if isinstance(articles, dict):
        if articles.get("ok"):
            del_part = f"、下架 {articles['deleted']}" if articles.get("deleted") else ""
            parts.append(f"文章新增 {articles.get('created', 0)}、更新 {articles.get('updated', 0)}{del_part}")
        elif articles.get("error"):
            errors.append(f"文章同步失败：{articles['error']}")

    videos = summary.get("videos")
    if isinstance(videos, dict):
        if videos.get("ok"):
            del_part = f"、下架 {videos['deleted']}" if videos.get("deleted") else ""
            parts.append(f"视频新增 {videos.get('created', 0)}、更新 {videos.get('updated', 0)}{del_part}")
        elif videos.get("error"):
            errors.append(f"视频同步失败：{videos['error']}")

    if parts and not errors:
        return "同步完成：" + "；".join(parts)
    if parts and errors:
        return "部分同步完成：" + "；".join(parts) + "（" + "；".join(errors) + "）"
    return "；".join(errors) or "公众号同步失败"


@admin_content_bp.route("/admin/content/sync", methods=["POST"])
@admin_required
def trigger_wechat_sync(current_user):
    """管理员手动触发微信公众号文章与视频同步，并清空课堂列表缓存。"""
    data = request.get_json(silent=True) or {}
    scope = (data.get("scope") or "all").strip().lower()
    if scope not in ("all", "article", "video"):
        return jsonify({"status": "error", "message": "scope 仅支持 all / article / video"}), 400

    force_full = bool(data.get("force_full", True))
    try:
        max_pages = max(1, min(int(data.get("max_pages", 10)), 20))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "max_pages 必须为正整数"}), 400

    summary = sync_wechat_all(scope=scope, max_pages=max_pages, force_full=force_full)
    results = [v for k, v in summary.items() if k in ("articles", "videos") and isinstance(v, dict)]
    any_ok = any(item.get("ok") for item in results)
    message = _format_sync_message(summary)

    if any_ok:
        clear_content_cache()
        return jsonify({"status": "success", "message": message, "data": summary})

    return jsonify({"status": "error", "message": message, "data": summary}), 400
