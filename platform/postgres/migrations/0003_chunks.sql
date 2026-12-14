-- The retrieval index, in Postgres (D3: pgvector replaces FAISS).
--
-- Written only by the embedding worker, which consumes menu.cdc.v1 (Debezium)
-- and docs.ingested.v1 (Airflow). The primary key is a stable chunk id, so
-- every write is an idempotent upsert and a replay changes nothing.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE chunks (
    tenant_id         text NOT NULL REFERENCES tenants (id),
    id                text NOT NULL,          -- e.g. menu:<item id>, kb:faq.md#3
    doc_type          text NOT NULL,          -- menu_item | knowledge | supplier_doc | ...
    source            text NOT NULL,          -- citation shown to the model
    content           text NOT NULL,
    metadata          jsonb NOT NULL DEFAULT '{}',
    -- Unchanged content is not re-embedded: embedding calls cost quota.
    content_hash      text NOT NULL,
    -- Fixed at 1024 (jina-embeddings-v3). A different model means a new
    -- column or table, never mixed vectors: they would be silently comparable.
    embedding         vector(1024) NOT NULL,
    embedding_model   text NOT NULL,
    -- Full-text side of hybrid search (phase 3).
    search            tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    -- When the source changed (event time) and when we indexed it: the
    -- difference is the freshness the pipeline promises.
    source_changed_at timestamptz,
    indexed_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, id)
);

CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_search_gin     ON chunks USING gin (search);
CREATE INDEX chunks_doc_type       ON chunks (tenant_id, doc_type);

ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE  ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON chunks
    USING (tenant_id = current_setting('app.tenant_id', true));
