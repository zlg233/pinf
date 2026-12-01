"""发布资格闸门：快照审核状态与检索加载过滤。

对应修复：
1. rag_import 不再把传入记录一律写成 approved；
2. ApprovedChunkStore 只加载 approved 片段。
"""

import json
from datetime import date

import numpy as np

from models import db
from models.rag_chunk import RagChunk
from utils.rag import ApprovedChunkStore, DIMENSION
from utils.rag_import import map_snapshot_rows


def _vector(seed=0):
    array = np.zeros(DIMENSION, dtype=np.float32)
    array[seed % DIMENSION] = 1.0
    return array.tobytes()


def _meta(**extra):
    meta = {"text": "早产儿出院后应在一到两周内首次随访。"}
    meta.update(extra)
    return json.dumps(meta, ensure_ascii=False)


def test_快照中未批准的片段被跳过():
    rows = [
        ("c-approved", _meta(review_status="approved", reviewed_at="2026-01-05"), _vector(0)),
        ("c-pending", _meta(review_status="pending_review", reviewed_at="2026-01-05"), _vector(1)),
        ("c-rejected", _meta(review_status="rejected", reviewed_at="2026-01-05"), _vector(2)),
    ]
    records, skipped = map_snapshot_rows(rows, "model-x")
    assert [record["id"] for record in records] == ["c-approved"]
    assert skipped == 2


def test_缺审核状态的快照按已批准处理():
    """试点快照本身就是人工审核后的产物，缺字段时沿用既有语义。"""
    rows = [("c-legacy", _meta(reviewed_at="2026-01-05"), _vector(0))]
    records, skipped = map_snapshot_rows(rows, "model-x")
    assert [record["id"] for record in records] == ["c-legacy"]
    assert records[0]["review_status"] == "approved"
    assert skipped == 0


def test_映射结果携带审核状态供写入使用():
    rows = [("c1", _meta(review_status="approved", reviewed_by="张医生", reviewed_at="2026-01-05"), _vector(0))]
    records, _ = map_snapshot_rows(rows, "model-x")
    assert records[0]["review_status"] == "approved"
    assert records[0]["reviewed_by"] == "张医生"


def test_检索加载只取已批准片段(app):
    with app.app_context():
        db.session.add(
            RagChunk(
                id="chunk-ok",
                content="已审核内容",
                embedding=_vector(0),
                meta={"title": "规范"},
                model_id="model-x",
                review_status="approved",
                reviewed_by="张医生",
                reviewed_at=date(2026, 1, 5),
            )
        )
        db.session.add(
            RagChunk(
                id="chunk-pending",
                content="待审内容",
                embedding=_vector(1),
                meta={"title": "草稿"},
                model_id="model-x",
                review_status="pending_review",
                reviewed_by="",
                reviewed_at=date(2026, 1, 5),
            )
        )
        db.session.commit()

        matrix, rows = ApprovedChunkStore().load()
        assert [row["id"] for row in rows] == ["chunk-ok"]
        assert matrix is not None and matrix.shape[0] == 1
