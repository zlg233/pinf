-- P1 review copy. Run once against an empty KB namespace on PostgreSQL 15.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE TABLE kb_documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sha256 text NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    title text NOT NULL CHECK (btrim(title) <> ''),
    source_type text NOT NULL CHECK (source_type IN ('file','url','text')),
    source_url text,
    raw_path text NOT NULL,
    mime text,
    pages integer CHECK (pages > 0),
    status text NOT NULL DEFAULT 'received' CHECK (status IN
        ('received','parsing','parsed','screening','pending_review','published','failed')),
    parse_engine text,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_run_at timestamptz,
    failure_reason text,
    allow_third_party boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE kb_chunks (
    id text PRIMARY KEY CHECK (id ~ '^[0-9a-f]{64}$'),
    document_id bigint NOT NULL REFERENCES kb_documents(id),
    seq integer NOT NULL CHECK (seq >= 0),
    content text NOT NULL CHECK (btrim(content) <> ''),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    locator text NOT NULL CHECK (btrim(locator) <> ''),
    screen_verdict text,
    screen_category text,
    screen_quality numeric,
    screen_reason text,
    review_status text NOT NULL DEFAULT 'pending_screen' CHECK (review_status IN
        ('pending_screen','pending_review','approved','rejected')),
    reviewed_by integer REFERENCES users(id),
    reviewed_at timestamptz,
    review_note text,
    UNIQUE (document_id, seq, content_hash),
    CHECK ((review_status IN ('approved','rejected') AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)
        OR (review_status IN ('pending_screen','pending_review') AND reviewed_by IS NULL AND reviewed_at IS NULL))
);
CREATE INDEX kb_chunks_queue ON kb_chunks(review_status, document_id, seq, id);
CREATE TABLE kb_releases (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_key text NOT NULL UNIQUE CHECK (release_key ~ '^[0-9a-f]{64}$'),
    chunk_ids jsonb NOT NULL CHECK (jsonb_typeof(chunk_ids) = 'array'),
    chunk_count integer GENERATED ALWAYS AS (jsonb_array_length(chunk_ids)) STORED,
    released_by integer NOT NULL REFERENCES users(id),
    released_at timestamptz NOT NULL DEFAULT now(),
    is_active boolean NOT NULL DEFAULT false,
    note text
);
CREATE UNIQUE INDEX kb_one_active_release ON kb_releases(is_active) WHERE is_active;
CREATE TABLE kb_quota (
    day date PRIMARY KEY,
    mineru_pages integer NOT NULL DEFAULT 0 CHECK (mineru_pages >= 0),
    llm_calls integer NOT NULL DEFAULT 0 CHECK (llm_calls >= 0),
    cost_estimate numeric(14,6) NOT NULL DEFAULT 0 CHECK (cost_estimate >= 0)
);
COMMIT;
