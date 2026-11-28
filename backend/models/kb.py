"""P1 候选知识库，生产表结构与评审 SQL 保持一致。"""
from datetime import date
from decimal import Decimal

from sqlalchemy import Computed, Identity, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from . import db


class _ArrayLength(FunctionElement):
    type = db.Integer()
    inherit_cache = True


@compiles(_ArrayLength, "postgresql")
def _pg_array_length(element, compiler, **kw):
    return "jsonb_array_length(%s)" % compiler.process(element.clauses, **kw)


@compiles(_ArrayLength, "sqlite")
def _sqlite_array_length(element, compiler, **kw):
    return "json_array_length(%s)" % compiler.process(element.clauses, **kw)


def _hash_checks(column):
    return (
        db.CheckConstraint(f"{column} ~ '^[0-9a-f]{{64}}$'").ddl_if(dialect="postgresql"),
        db.CheckConstraint(f"length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'").ddl_if(dialect="sqlite"),
    )


def _trimmed_check(expression):
    return (
        db.CheckConstraint(expression).ddl_if(dialect="postgresql"),
        db.CheckConstraint(expression.replace("btrim(", "trim(")).ddl_if(dialect="sqlite"),
    )


class _KbRecord:
    def to_dict(self):
        data = {}
        for column in self.__table__.columns:
            first, *rest = column.name.split("_")
            key = first + "".join(word.title() for word in rest)
            value = getattr(self, column.name)
            if isinstance(value, date):
                value = value.isoformat()
            elif isinstance(value, Decimal):
                value = str(value)
            data[key] = value
        return data


class KbDocument(_KbRecord, db.Model):
    __tablename__ = "kb_documents"
    __table_args__ = (
        *_hash_checks("sha256"),
        *_trimmed_check("btrim(title) <> ''"),
        db.CheckConstraint("source_type IN ('file','url','text')"),
        db.CheckConstraint("pages > 0"),
        db.CheckConstraint("status IN ('received','parsing','parsed','screening','pending_review','published','failed')"),
        db.CheckConstraint("attempts >= 0"),
    )

    id = db.Column(db.BigInteger().with_variant(db.Integer(), "sqlite"), Identity(always=True), primary_key=True)
    sha256 = db.Column(db.Text, nullable=False, unique=True)
    title = db.Column(db.Text, nullable=False)
    source_type = db.Column(db.Text, nullable=False)
    source_url = db.Column(db.Text)
    raw_path = db.Column(db.Text, nullable=False)
    mime = db.Column(db.Text)
    pages = db.Column(db.Integer)
    status = db.Column(db.Text, nullable=False, server_default="received")
    parse_engine = db.Column(db.Text)
    attempts = db.Column(db.Integer, nullable=False, server_default=text("0"))
    next_run_at = db.Column(db.DateTime(timezone=True))
    failure_reason = db.Column(db.Text)
    allow_third_party = db.Column(db.Boolean, nullable=False, server_default=db.false())
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())


class KbChunk(_KbRecord, db.Model):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        *_hash_checks("id"),
        *_hash_checks("content_hash"),
        db.CheckConstraint("seq >= 0"),
        *_trimmed_check("btrim(content) <> ''"),
        *_trimmed_check("btrim(locator) <> ''"),
        db.CheckConstraint("review_status IN ('pending_screen','pending_review','approved','rejected')"),
        db.CheckConstraint(
            "(review_status IN ('approved','rejected') AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL) OR "
            "(review_status IN ('pending_screen','pending_review') AND reviewed_by IS NULL AND reviewed_at IS NULL)"
        ),
        db.UniqueConstraint("document_id", "seq", "content_hash"),
        db.Index("kb_chunks_queue", "review_status", "document_id", "seq", "id"),
    )

    id = db.Column(db.Text, primary_key=True)
    document_id = db.Column(db.BigInteger, db.ForeignKey("kb_documents.id"), nullable=False)
    seq = db.Column(db.Integer, nullable=False)
    content = db.Column(db.Text, nullable=False)
    content_hash = db.Column(db.Text, nullable=False)
    locator = db.Column(db.Text, nullable=False)
    screen_verdict = db.Column(db.Text)
    screen_category = db.Column(db.Text)
    screen_quality = db.Column(db.Numeric)
    screen_reason = db.Column(db.Text)
    review_status = db.Column(db.Text, nullable=False, server_default="pending_screen")
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    reviewed_at = db.Column(db.DateTime(timezone=True))
    review_note = db.Column(db.Text)


class KbRelease(_KbRecord, db.Model):
    __tablename__ = "kb_releases"
    __table_args__ = (
        *_hash_checks("release_key"),
        db.CheckConstraint("jsonb_typeof(chunk_ids) = 'array'").ddl_if(dialect="postgresql"),
        db.CheckConstraint("json_type(chunk_ids) = 'array'").ddl_if(dialect="sqlite"),
        db.Index("kb_one_active_release", "is_active", unique=True,
                 postgresql_where=text("is_active"), sqlite_where=text("is_active")),
    )

    id = db.Column(db.BigInteger().with_variant(db.Integer(), "sqlite"), Identity(always=True), primary_key=True)
    release_key = db.Column(db.Text, nullable=False, unique=True)
    chunk_ids = db.Column(db.JSON().with_variant(JSONB(), "postgresql"), nullable=False)
    chunk_count = db.Column(db.Integer, Computed(_ArrayLength(db.column("chunk_ids")), persisted=True))
    released_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    released_at = db.Column(db.DateTime(timezone=True), nullable=False, server_default=func.now())
    is_active = db.Column(db.Boolean, nullable=False, server_default=db.false())
    note = db.Column(db.Text)


class KbQuota(_KbRecord, db.Model):
    __tablename__ = "kb_quota"
    __table_args__ = (
        db.CheckConstraint("mineru_pages >= 0"),
        db.CheckConstraint("llm_calls >= 0"),
        db.CheckConstraint("cost_estimate >= 0"),
    )

    day = db.Column(db.Date, primary_key=True)
    mineru_pages = db.Column(db.Integer, nullable=False, server_default=text("0"))
    llm_calls = db.Column(db.Integer, nullable=False, server_default=text("0"))
    cost_estimate = db.Column(db.Numeric(14, 6), nullable=False, server_default=text("0"))


KB_TABLES = tuple(model.__table__ for model in (KbDocument, KbChunk, KbRelease, KbQuota))
