import json
import time
import logging
from datetime import datetime

from flask import current_app, has_app_context

from models import db
from models.content import Article
from models.sync_state import SyncState
from models.video import Video
from utils.wechat_official import (
    WechatOfficialError,
    get_article_by_id,
    get_draft_records,
    get_material_detail,
    get_material_list,
    get_publication_records,
)
from utils.article_normalizer import normalize_article_html

WECHAT_SYNC_CURSOR_KEY = "wechat_sync.last_update_ts"
WECHAT_VIDEO_SYNC_CURSOR_KEY = "wechat_sync.video_last_update_ts"
logger = logging.getLogger(__name__)


def _read_state_int(key, default=0):
    state = SyncState.query.filter_by(key=key).first()
    if not state:
        return default
    try:
        return int(state.value)
    except (TypeError, ValueError):
        return default


def _write_state_int(key, value):
    state = SyncState.query.filter_by(key=key).first()
    string_value = str(int(value))
    if state:
        state.value = string_value
    else:
        db.session.add(SyncState(key=key, value=string_value))


def _call_with_retry(func, *args, retry=3, **kwargs):
    retry = max(int(retry), 1)
    last_error = None
    for attempt in range(retry):
        try:
            return func(*args, **kwargs)
        except WechatOfficialError as exc:
            last_error = exc
            logger.warning(
                "微信接口调用失败（第 %s/%s 次）: %s",
                attempt + 1,
                retry,
                exc,
            )
            if attempt == retry - 1:
                break
            time.sleep(min(2 ** attempt, 4))
    raise last_error


def _parse_publish_date(news_item):
    timestamp = news_item.get("update_time") or news_item.get("create_time") or 0
    try:
        parsed = datetime.fromtimestamp(int(timestamp))
    except (TypeError, ValueError, OSError):
        return None
    return parsed.date()


def _pick_source_url(news_item):
    for key in ("content_url", "url"):
        value = (news_item.get(key) or "").strip()
        if value:
            return value
    return ""


def _pick_cover_url(news_item):
    for key in ("thumb_url", "cover", "cover_url"):
        value = (news_item.get(key) or "").strip()
        if value:
            return value
    return ""


def _pick_content(news_item):
    html = (news_item.get("content") or "").strip()
    if html:
        return html
    digest = (news_item.get("digest") or "").strip()
    if digest:
        return digest
    return "暂无内容"


def _extract_news_items(batch_payload):
    items = batch_payload.get("item") or []
    all_news = []
    for row in items:
        content = row.get("content") or {}
        news_items = content.get("news_item") or []
        article_id = (row.get("article_id") or "").strip()
        row_update_time = row.get("update_time")
        row_create_time = row.get("create_time")
        if news_items:
            for news in news_items:
                normalized = dict(news)
                if article_id and not normalized.get("article_id"):
                    normalized["article_id"] = article_id
                if row_update_time and not normalized.get("update_time"):
                    normalized["update_time"] = row_update_time
                if row_create_time and not normalized.get("create_time"):
                    normalized["create_time"] = row_create_time
                all_news.append(normalized)
            continue
        if article_id:
            detail_payload = _call_with_retry(get_article_by_id, article_id)
            detail_items = detail_payload.get("news_item")
            if isinstance(detail_items, dict):
                detail_items = detail_items.get("news_item")
            if not detail_items:
                article_payload = detail_payload.get("article")
                if isinstance(article_payload, dict):
                    detail_items = article_payload.get("news_item")
                elif isinstance(article_payload, list):
                    detail_items = article_payload
            if not isinstance(detail_items, list):
                detail_items = []
            for news in detail_items:
                normalized = dict(news)
                normalized["article_id"] = article_id
                if row_update_time and not normalized.get("update_time"):
                    normalized["update_time"] = row_update_time
                if row_create_time and not normalized.get("create_time"):
                    normalized["create_time"] = row_create_time
                all_news.append(normalized)
    return all_news


def _extract_draft_news_items(batch_payload):
    """提取公众号草稿箱条目，wechat_article_id 采用 {media_id}_{idx} 以无缝兼容存量数据。"""
    items = batch_payload.get("item") or []
    all_news = []
    for row in items:
        media_id = (row.get("media_id") or "").strip()
        content = row.get("content") or {}
        news_items = content.get("news_item") or []
        row_update_time = row.get("update_time")
        row_create_time = row.get("create_time")
        for idx, news in enumerate(news_items):
            normalized = dict(news)
            if media_id:
                normalized["article_id"] = f"{media_id}_{idx}"
            if row_update_time and not normalized.get("update_time"):
                normalized["update_time"] = row_update_time
            if row_create_time and not normalized.get("create_time"):
                normalized["create_time"] = row_create_time
            all_news.append(normalized)
    return all_news


def _resolve_article_source(source):
    if source is not None:
        val = str(source).strip().lower()
    elif has_app_context():
        val = str(current_app.config.get("WECHAT_ARTICLE_SOURCE") or "draft").strip().lower()
    else:
        val = "draft"
    return val if val in ("draft", "freepublish") else "draft"


def _resolve_delete_missing(delete_missing):
    if delete_missing is not None:
        return bool(delete_missing)
    if has_app_context():
        return bool(current_app.config.get("WECHAT_SYNC_DELETE_MISSING", True))
    return True


def _upsert_article_from_news(news_item):
    title = (news_item.get("title") or "").strip()
    source_url = _pick_source_url(news_item)
    wechat_article_id = (news_item.get("article_id") or "").strip() or None
    if not title or (not source_url and not wechat_article_id):
        return "skipped", None, 0

    publish_date = _parse_publish_date(news_item)
    update_time = int(news_item.get("update_time") or news_item.get("create_time") or 0)
    author = (news_item.get("author") or "").strip() or None
    digest = _pick_content(news_item)
    cover_url = _pick_cover_url(news_item)

    article = None
    if wechat_article_id:
        article = Article.query.filter_by(wechat_article_id=wechat_article_id).first()
    if not article and source_url:
        article = Article.query.filter_by(source_url=source_url).first()
    if article:
        article.title = title[:200]
        article.content = digest
        article.content_normalized = normalize_article_html(digest)
        article.cover_url = (cover_url[:500] if cover_url else None) or article.cover_url
        article.author = (author[:100] if author else None) or article.author
        article.wechat_article_id = wechat_article_id or article.wechat_article_id
        article.source_url = (source_url[:1000] if source_url else None) or article.source_url
        article.publish_date = publish_date or article.publish_date
        if not article.tags:
            article.tags = json.dumps(["公众号"], ensure_ascii=False)
        return "updated", article, update_time

    article = Article(
        title=title[:200],
        content=digest,
        content_normalized=normalize_article_html(digest),
        wechat_article_id=wechat_article_id,
        source_url=source_url[:1000] if source_url else None,
        cover_url=cover_url[:500] if cover_url else None,
        author=author[:100] if author else None,
        category=None,
        publish_date=publish_date,
        tags=json.dumps(["公众号"], ensure_ascii=False),
    )
    db.session.add(article)
    return "created", article, update_time


def sync_wechat_articles(
    max_pages=10,
    count=20,
    retry=3,
    force_full=False,
    source=None,
    delete_missing=None,
):
    max_pages = max(1, int(max_pages))
    count = min(max(1, int(count)), 20)
    retry = max(1, int(retry))
    resolved_source = _resolve_article_source(source)
    should_delete_missing = _resolve_delete_missing(delete_missing)
    # 镜像删除需要完整拉完远端列表，强制关闭增量提前中断
    effective_force_full = bool(force_full) or should_delete_missing

    created = 0
    updated = 0
    skipped = 0
    deleted = 0
    pages = 0
    total_remote = 0
    offset = 0
    reached_end = False
    seen_article_ids = set()
    cursor_before = 0 if effective_force_full else _read_state_int(WECHAT_SYNC_CURSOR_KEY, default=0)
    cursor_after = cursor_before
    logger.info(
        "开始同步公众号文章: source=%s, force_full=%s, delete_missing=%s, max_pages=%s, count=%s",
        resolved_source,
        effective_force_full,
        should_delete_missing,
        max_pages,
        count,
    )

    try:
        while pages < max_pages:
            fetcher = get_draft_records if resolved_source == "draft" else get_publication_records
            payload = _call_with_retry(
                fetcher,
                offset=offset,
                count=count,
                no_content=0,
                retry=retry,
            )
            pages += 1
            total_remote = max(total_remote, int(payload.get("total_count") or 0))
            news_items = (
                _extract_draft_news_items(payload)
                if resolved_source == "draft"
                else _extract_news_items(payload)
            )
            if not news_items:
                reached_end = True
                break

            newer_count = 0
            for news_item in news_items:
                result, article, update_time = _upsert_article_from_news(news_item)
                if article and article.wechat_article_id:
                    seen_article_ids.add(article.wechat_article_id)
                if update_time > cursor_before:
                    newer_count += 1
                if update_time > cursor_after:
                    cursor_after = update_time
                if result == "created":
                    created += 1
                elif result == "updated":
                    updated += 1
                else:
                    skipped += 1

            db.session.commit()

            item_count = int(payload.get("item_count") or 0)
            offset += item_count
            if not effective_force_full and cursor_before > 0 and newer_count == 0:
                break
            if item_count < count or offset >= total_remote:
                reached_end = True
                break

        if should_delete_missing and reached_end:
            existing_wechat_articles = Article.query.filter(Article.wechat_article_id.isnot(None)).all()
            for row in existing_wechat_articles:
                if row.wechat_article_id not in seen_article_ids:
                    db.session.delete(row)
                    deleted += 1
            if deleted:
                db.session.commit()
                logger.info("镜像清理已从公众号删除的文章: deleted=%s", deleted)

        if cursor_after > cursor_before:
            _write_state_int(WECHAT_SYNC_CURSOR_KEY, cursor_after)
            db.session.commit()
    except WechatOfficialError:
        db.session.rollback()
        logger.exception("公众号同步失败（微信接口错误）")
        raise
    except Exception:
        db.session.rollback()
        logger.exception("公众号同步失败（系统错误）")
        raise

    result = {
        "source": resolved_source,
        "created": created,
        "updated": updated,
        "deleted": deleted,
        "skipped": skipped,
        "pages": pages,
        "countPerPage": count,
        "remoteTotal": total_remote,
        "processedOffset": offset,
        "cursorBefore": cursor_before,
        "cursorAfter": cursor_after,
        "forceFull": effective_force_full,
    }
    logger.info("公众号同步完成: %s", result)
    return result


def _parse_update_datetime(raw_ts):
    try:
        ts = int(raw_ts or 0)
        if ts <= 0:
            return None
        return datetime.fromtimestamp(ts)
    except (TypeError, ValueError, OSError):
        return None


def _upsert_video_from_material(item, detail):
    media_id = (item.get("media_id") or "").strip()
    if not media_id:
        return "skipped", None, 0

    update_time = int(item.get("update_time") or 0)
    wechat_update_dt = _parse_update_datetime(update_time)
    name = (item.get("name") or "").strip() or None
    url = (item.get("url") or "").strip() or None

    detail = detail if isinstance(detail, dict) else {}
    title = (detail.get("title") or name or "").strip()
    if not title:
        return "skipped", None, update_time
    description = (detail.get("description") or "").strip() or None
    down_url = (detail.get("down_url") or "").strip() or None

    video = Video.query.filter_by(media_id=media_id).first()
    if video:
        video.title = title
        video.name = name or video.name
        video.description = description if description is not None else video.description
        video.down_url = down_url or video.down_url
        video.url = url or video.url
        video.wechat_update_time = wechat_update_dt or video.wechat_update_time
        return "updated", video, update_time

    video = Video(
        media_id=media_id,
        name=name,
        url=url,
        title=title,
        description=description,
        down_url=down_url,
        wechat_update_time=wechat_update_dt,
    )
    db.session.add(video)
    return "created", video, update_time


def sync_wechat_videos(max_pages=10, count=20, retry=3, force_full=False, delete_missing=None):
    """从微信公众号永久素材库（视频）同步视频到 videos 表。"""
    max_pages = max(1, int(max_pages))
    count = min(max(1, int(count)), 20)
    retry = max(1, int(retry))
    should_delete_missing = _resolve_delete_missing(delete_missing)
    effective_force_full = bool(force_full) or should_delete_missing

    created = 0
    updated = 0
    deleted = 0
    skipped = 0
    pages = 0
    total_remote = 0
    offset = 0
    reached_end = False
    seen_media_ids = set()
    cursor_before = 0 if effective_force_full else _read_state_int(WECHAT_VIDEO_SYNC_CURSOR_KEY, default=0)
    cursor_after = cursor_before

    try:
        while pages < max_pages:
            payload = _call_with_retry(
                get_material_list,
                material_type="video",
                offset=offset,
                count=count,
                retry=retry,
            )
            pages += 1
            total_remote = max(total_remote, int(payload.get("total_count") or 0))
            items = payload.get("item") or []
            if not items:
                reached_end = True
                break

            newer_count = 0
            for item in items:
                media_id = (item.get("media_id") or "").strip()
                if not media_id:
                    skipped += 1
                    continue
                seen_media_ids.add(media_id)
                detail = _call_with_retry(get_material_detail, media_id, retry=retry)
                status, _, update_time = _upsert_video_from_material(item, detail)
                if update_time > cursor_before:
                    newer_count += 1
                if update_time > cursor_after:
                    cursor_after = update_time
                if status == "created":
                    created += 1
                elif status == "updated":
                    updated += 1
                else:
                    skipped += 1

            db.session.commit()

            item_count = int(payload.get("item_count") or len(items))
            offset += item_count
            if not effective_force_full and cursor_before > 0 and newer_count == 0:
                break
            if item_count < count or offset >= total_remote:
                reached_end = True
                break

        if should_delete_missing and reached_end:
            existing_wechat_videos = Video.query.filter(Video.media_id.isnot(None)).all()
            for row in existing_wechat_videos:
                if row.media_id not in seen_media_ids:
                    db.session.delete(row)
                    deleted += 1
            if deleted:
                db.session.commit()
                logger.info("镜像清理已从公众号素材库删除的视频: deleted=%s", deleted)

        if cursor_after > cursor_before:
            _write_state_int(WECHAT_VIDEO_SYNC_CURSOR_KEY, cursor_after)
            db.session.commit()
    except WechatOfficialError:
        db.session.rollback()
        logger.exception("公众号视频同步失败（微信接口错误）")
        raise
    except Exception:
        db.session.rollback()
        logger.exception("公众号视频同步失败（系统错误）")
        raise

    return {
        "created": created,
        "updated": updated,
        "deleted": deleted,
        "skipped": skipped,
        "pages": pages,
        "countPerPage": count,
        "remoteTotal": total_remote,
        "processedOffset": offset,
        "cursorBefore": cursor_before,
        "cursorAfter": cursor_after,
        "forceFull": effective_force_full,
    }


def sync_wechat_all(
    scope="all",
    max_pages=10,
    count=20,
    retry=3,
    force_full=False,
    source=None,
    delete_missing=None,
):
    """统一同步公众号文章与视频；单边失败不阻断另一边，便于管理员查看明细。"""
    normalized_scope = (scope or "all").strip().lower()
    if normalized_scope not in ("all", "article", "video"):
        normalized_scope = "all"

    summary = {"scope": normalized_scope}

    if normalized_scope in ("all", "article"):
        try:
            res = sync_wechat_articles(
                max_pages=max_pages,
                count=count,
                retry=retry,
                force_full=force_full,
                source=source,
                delete_missing=delete_missing,
            )
            summary["articles"] = {"ok": True, **res}
        except (WechatOfficialError, Exception) as exc:  # noqa: BLE001
            summary["articles"] = {"ok": False, "error": str(exc)}

    if normalized_scope in ("all", "video"):
        try:
            res = sync_wechat_videos(
                max_pages=max_pages,
                count=count,
                retry=retry,
                force_full=force_full,
                delete_missing=delete_missing,
            )
            summary["videos"] = {"ok": True, **res}
        except (WechatOfficialError, Exception) as exc:  # noqa: BLE001
            summary["videos"] = {"ok": False, "error": str(exc)}

    return summary
