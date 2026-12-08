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
