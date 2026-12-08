"""
Tests for wechat_content_sync helper functions.
"""
from utils.wechat_content_sync import _pick_content


class TestPickContent:
    """Test _pick_content function."""

    def test_returns_html_when_content_present(self):
        """优先返回完整 HTML 内容。"""
        news_item = {
            "content": "<p>这是完整文章内容</p><img src='x.jpg'/>",
            "digest": "这是摘要",
        }
        assert _pick_content(news_item) == "<p>这是完整文章内容</p><img src='x.jpg'/>"

    def test_falls_back_to_digest_when_no_content(self):
        """content 为空时降级到 digest。"""
        news_item = {"content": "", "digest": "只有摘要"}
        assert _pick_content(news_item) == "只有摘要"

    def test_falls_back_to_digest_when_content_missing(self):
        """content 字段不存在时降级到 digest。"""
        news_item = {"digest": "只有摘要"}
        assert _pick_content(news_item) == "只有摘要"

    def test_returns_default_when_both_empty(self):
        """content 和 digest 都为空时返回默认文本。"""
        assert _pick_content({}) == "暂无内容"
        assert _pick_content({"content": "  ", "digest": ""}) == "暂无内容"


class TestSyncWechatVideos:
    def test_creates_and_updates_videos_while_preserving_category(self, app, monkeypatch):
        from models import db
        from models.video import Video
        import utils.wechat_content_sync as sync_mod

        with app.app_context():
            existing = Video(
                media_id="vid-existing",
                title="旧标题",
                category="入院时",
            )
            db.session.add(existing)
            db.session.commit()

        monkeypatch.setattr(
            sync_mod,
            "get_material_list",
            lambda material_type="video", offset=0, count=20: {
                "total_count": 2,
                "item_count": 2,
                "item": [
                    {
                        "media_id": "vid-new",
                        "name": "母乳含接.mp4",
                        "update_time": 1730505600,
                        "url": "https://mp.weixin.qq.com/cover1",
                    },
                    {
                        "media_id": "vid-existing",
                        "name": "袋鼠式护理.mp4",
                        "update_time": 1730505700,
                        "url": "https://mp.weixin.qq.com/cover2",
                    },
                ],
            },
        )
        monkeypatch.setattr(
            sync_mod,
            "get_material_detail",
            lambda media_id: (
                {
                    "title": "母乳喂养正确含接姿势",
                    "description": "演示视频",
                    "down_url": "http://mp.weixin.qq.com/mp/mp/video?mid=1",
                }
                if media_id == "vid-new"
                else {
                    "title": "袋鼠式护理（更新版）",
                    "description": "新版描述",
                    "down_url": "http://mp.weixin.qq.com/mp/mp/video?mid=2",
                }
            ),
        )

        with app.app_context():
            result = sync_mod.sync_wechat_videos(max_pages=2, count=20, force_full=True)
            assert result["created"] == 1
            assert result["updated"] == 1
            assert result["skipped"] == 0

            v_new = Video.query.filter_by(media_id="vid-new").first()
            assert v_new is not None
            assert v_new.title == "母乳喂养正确含接姿势"
            assert v_new.down_url == "http://mp.weixin.qq.com/mp/mp/video?mid=1"
            assert v_new.category is None

            v_old = Video.query.filter_by(media_id="vid-existing").first()
            assert v_old.title == "袋鼠式护理（更新版）"
            # 管理员已设定的出院状态分类必须保留不被覆盖
            assert v_old.category == "入院时"

    def test_sync_wechat_all_handles_partial_failure(self, app, monkeypatch):
        from utils.wechat_official import WechatOfficialError
        import utils.wechat_content_sync as sync_mod

        monkeypatch.setattr(
            sync_mod,
            "sync_wechat_articles",
            lambda **k: {"created": 2, "updated": 1, "skipped": 0},
        )
        monkeypatch.setattr(
            sync_mod,
            "sync_wechat_videos",
            lambda **k: (_ for _ in ()).throw(WechatOfficialError("微信接口调用失败: 48001 api unauthorized")),
        )

        with app.app_context():
            summary = sync_mod.sync_wechat_all(scope="all", force_full=False)
            assert summary["articles"]["ok"] is True
            assert summary["articles"]["created"] == 2
            assert summary["videos"]["ok"] is False
            assert "48001" in summary["videos"]["error"]


class TestWechatStableTokenAndDraftMirror:
    def test_get_access_token_uses_stable_token_endpoint(self, app, monkeypatch):
        import utils.wechat_official as wo

        called = {}

        class FakeResp:
            def json(self):
                return {"access_token": "stable_tok_123", "expires_in": 7200}

        def fake_post(url, json=None, timeout=10):
            called["url"] = url
            called["json"] = json
            return FakeResp()

        monkeypatch.setattr(wo.requests, "post", fake_post)
        wo._TOKEN_CACHE["access_token"] = ""
        wo._TOKEN_CACHE["expires_at"] = 0.0

        with app.app_context():
            app.config["WECHAT_APP_ID"] = "wx_test_id"
            app.config["WECHAT_APP_SECRET"] = "wx_test_secret"
            token = wo.get_access_token(force_refresh=True)
            assert token == "stable_tok_123"
            assert called["url"] == "https://api.weixin.qq.com/cgi-bin/stable_token"
            assert called["json"]["force_refresh"] is True

    def test_sync_draft_articles_uses_media_idx_and_deletes_missing(self, app, monkeypatch):
        from models import db
        from models.content import Article
        import utils.wechat_content_sync as sync_mod

        with app.app_context():
            db.session.add(
                Article(
                    title="已存在草稿",
                    content="<p>旧内容</p>",
                    wechat_article_id="draft_keep_0",
                    source_url="https://mp.weixin.qq.com/s/keep",
                    category="出院后",
                )
            )
            db.session.add(
                Article(
                    title="已从公众号删除的旧草稿",
                    content="<p>该删</p>",
                    wechat_article_id="draft_deleted_0",
                    source_url="https://mp.weixin.qq.com/s/del",
                )
            )
            db.session.commit()

        monkeypatch.setattr(
            sync_mod,
            "get_draft_records",
            lambda offset=0, count=20, no_content=0: {
                "total_count": 2,
                "item_count": 2,
                "item": [
                    {
                        "media_id": "draft_keep",
                        "update_time": 1730600000,
                        "content": {
                            "news_item": [
                                {
                                    "title": "已存在草稿（更新）",
                                    "content": "<p>新正文</p>",
                                    "url": "https://mp.weixin.qq.com/s/keep",
                                    "author": "护理团队",
                                }
                            ]
                        },
                    },
                    {
                        "media_id": "draft_new",
                        "update_time": 1730600100,
                        "content": {
                            "news_item": [
                                {
                                    "title": "全新草稿",
                                    "content": "<p>欢迎阅读</p>",
                                    "url": "https://mp.weixin.qq.com/s/new",
                                    "author": "护理团队",
                                }
                            ]
                        },
                    },
                ],
            },
        )

        with app.app_context():
            res = sync_mod.sync_wechat_articles(
                source="draft",
                delete_missing=True,
                force_full=True,
            )
            assert res["created"] == 1
            assert res["updated"] == 1
            assert res["deleted"] == 1
            kept = Article.query.filter_by(wechat_article_id="draft_keep_0").first()
            assert kept is not None
            assert kept.title == "已存在草稿（更新）"
            assert kept.category == "出院后"
            assert kept.content_normalized
            assert Article.query.filter_by(wechat_article_id="draft_new_0").first() is not None
            assert Article.query.filter_by(wechat_article_id="draft_deleted_0").first() is None

    def test_sync_videos_deletes_missing_when_enabled(self, app, monkeypatch):
        from models import db
        from models.video import Video
        import utils.wechat_content_sync as sync_mod

        with app.app_context():
            db.session.add(Video(media_id="vid_keep", title="保留"))
            db.session.add(Video(media_id="vid_gone", title="已下架"))
            db.session.commit()

        monkeypatch.setattr(
            sync_mod,
            "get_material_list",
            lambda material_type="video", offset=0, count=20: {
                "total_count": 1,
                "item_count": 1,
                "item": [{"media_id": "vid_keep", "name": "保留.mp4", "update_time": 1730600000}],
            },
        )
        monkeypatch.setattr(
            sync_mod,
            "get_material_detail",
            lambda media_id: {"title": "保留视频", "description": "ok", "down_url": "http://mp.weixin.qq.com/mp/mp/video?mid=9"},
        )

        with app.app_context():
            res = sync_mod.sync_wechat_videos(force_full=True, delete_missing=True)
            assert res["deleted"] == 1
            assert Video.query.filter_by(media_id="vid_keep").first() is not None
            assert Video.query.filter_by(media_id="vid_gone").first() is None

    def test_post_wechat_json_decodes_utf8_even_when_header_lacks_charset(self, app, monkeypatch):
        import json as _json
        import requests
        import utils.wechat_official as wo

        resp = requests.Response()
        resp.status_code = 200
        # 模拟微信 draft/batchget 与 material 接口返回 text/plain 且不带 charset，
        # requests.adapters 会将 encoding 设为 ISO-8859-1，导致 response.json() 把中文全解成乱码
        resp.headers["Content-Type"] = "text/plain"
        resp.encoding = "ISO-8859-1"
        resp._content = _json.dumps(
            {"errcode": 0, "item": [{"title": "母乳的储存、解冻与强化指南"}]},
            ensure_ascii=False,
        ).encode("utf-8")

        monkeypatch.setattr(wo, "get_access_token", lambda force_refresh=False: "tok")
        monkeypatch.setattr(wo.requests, "post", lambda *a, **k: resp)

        with app.app_context():
            app.config["WECHAT_APP_ID"] = "wx_id"
            app.config["WECHAT_APP_SECRET"] = "wx_secret"
            data = wo._post_wechat_json("https://api.weixin.qq.com/cgi-bin/draft/batchget", {})
            assert data["item"][0]["title"] == "母乳的储存、解冻与强化指南"
