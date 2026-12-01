"""Set KB_TEST_PG15_URL to an isolated local PostgreSQL 15 database to run."""
import os
from pathlib import Path
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError

from models import db
from models.kb import KB_TABLES
from utils.db_migrations import run_migrations


_CATALOG = (
    "SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
    "a.attidentity, a.attgenerated, pg_get_expr(d.adbin, d.adrelid) "
    "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid "
    "LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum "
    "WHERE c.relnamespace=current_schema()::regnamespace AND c.relkind='r' "
    "AND left(c.relname,3)='kb_' AND a.attnum>0 AND NOT a.attisdropped ORDER BY 1,a.attnum",
    "SELECT c.relname, k.contype, pg_get_constraintdef(k.oid) FROM pg_constraint k "
    "JOIN pg_class c ON c.oid=k.conrelid WHERE c.relnamespace=current_schema()::regnamespace "
    "AND left(c.relname,3)='kb_' ORDER BY 1,2,3",
    "SELECT tablename, indexname, replace(indexdef, current_schema() || '.', '') "
    "FROM pg_indexes WHERE schemaname=current_schema() AND left(tablename,3)='kb_' ORDER BY 1,2",
)


def _signature(connection):
    return [connection.execute(text(query)).fetchall() for query in _CATALOG]


def test_pg15_migration_matches_review_sql():
    url = os.getenv("KB_TEST_PG15_URL")
    if not url:
        pytest.skip("KB_TEST_PG15_URL is unset")
    assert make_url(url).host in {"localhost", "127.0.0.1", "::1"}
    engine = create_engine(url)
    token = uuid4().hex
    reference, actual = "kb_ref_" + token, "kb_actual_" + token
    review_sql = (Path(__file__).resolve().parents[3] / "docs/plans/KB-P1-schema.sql").read_text("utf-8")
    try:
        with engine.begin() as connection:
            assert connection.execute(text("SHOW server_version_num")).scalar_one()[:2] == "15"
            connection.exec_driver_sql(f'CREATE SCHEMA "{reference}"')
            connection.exec_driver_sql(f'CREATE SCHEMA "{actual}"')
        with engine.connect() as connection:
            connection.exec_driver_sql(f'SET search_path TO "{reference}"')
            connection.exec_driver_sql("CREATE TABLE users (id integer PRIMARY KEY)")
            connection.exec_driver_sql(review_sql)
            expected = _signature(connection)

        app = Flask(__name__)
        app.config.update(SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_ENGINE_OPTIONS={
            "connect_args": {"options": f"-csearch_path={actual}"}
        })
        db.init_app(app)
        with app.app_context():
            db.metadata.create_all(bind=db.engine, tables=[t for t in db.metadata.sorted_tables if t not in KB_TABLES])
            # An untracked same-name table must abort before writing the ledger.
            db.session.execute(text("CREATE TABLE kb_chunks (id text)"))
            db.session.commit()
            with pytest.raises(ProgrammingError):
                run_migrations(db)
            assert db.session.execute(text("SELECT to_regclass('kb_documents')")).scalar_one() is None
            db.session.execute(text("DROP TABLE kb_chunks"))
            db.session.commit()
            run_migrations(db)
            run_migrations(db)
            assert _signature(db.session) == expected
            assert db.session.execute(text(
                "SELECT count(*) FROM schema_migrations WHERE id='2026_11_27_create_kb_tables'"
            )).scalar_one() == 1
            db.session.remove()
            db.engine.dispose()
    finally:
        with engine.begin() as connection:
            for schema in (reference, actual):
                connection.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        engine.dispose()
