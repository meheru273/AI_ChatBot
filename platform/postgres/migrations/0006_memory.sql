-- Long-term memory (phase 6): what we know about a guest across conversations,
-- and what managers have taught the copilot.

-- Raw turns, as consumed from conversation.turns.v1. The consolidator marks
-- them done in the same transaction that writes what it learned from them.
CREATE TABLE conversation_turns (
    tenant_id       text NOT NULL REFERENCES tenants (id),
    turn_id         uuid NOT NULL,
    user_id         text NOT NULL,
    thread_id       text NOT NULL,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    created_at      timestamptz NOT NULL,
    consolidated_at timestamptz,
    PRIMARY KEY (tenant_id, turn_id)      -- a redelivered turn is ignored
);
CREATE INDEX conversation_turns_pending ON conversation_turns (tenant_id, thread_id)
    WHERE consolidated_at IS NULL;

-- Semantic memory. Bi-temporal, so it keeps two histories apart:
--   valid_from / valid_to          when the fact was true in the world
--   recorded_at / superseded_at    when we believed this row
-- A row is never edited except to set superseded_at. Closing a fact writes a
-- new version of it with valid_to set, so "what did we believe on 1 December"
-- stays answerable.
CREATE TABLE memory_facts (
    tenant_id     text NOT NULL REFERENCES tenants (id),
    id            uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id       text NOT NULL,
    attribute     text NOT NULL,          -- allergy | diet | spice | favourite | ...
    value         text NOT NULL,          -- normalised: 'sesame', 'vegetarian'
    slot          text NOT NULL,          -- facts in one slot contradict each other
    statement     text NOT NULL,          -- what the model reads
    importance    smallint NOT NULL CHECK (importance BETWEEN 1 AND 10),
    valid_from    timestamptz NOT NULL,
    valid_to      timestamptz,
    recorded_at   timestamptz NOT NULL DEFAULT now(),
    superseded_at timestamptz,
    source        text NOT NULL,          -- 'hot_path' or 'consolidator'
    embedding     vector(1024) NOT NULL,
    PRIMARY KEY (tenant_id, id)
);
-- At most one fact per slot is both believed and still true.
CREATE UNIQUE INDEX memory_facts_current ON memory_facts (tenant_id, user_id, slot)
    WHERE superseded_at IS NULL AND valid_to IS NULL;

-- Episodic memory: one summary per conversation.
CREATE TABLE memory_episodes (
    tenant_id   text NOT NULL REFERENCES tenants (id),
    user_id     text NOT NULL,
    thread_id   text NOT NULL,
    summary     text NOT NULL,
    importance  smallint NOT NULL CHECK (importance BETWEEN 1 AND 10),
    happened_at timestamptz NOT NULL,
    embedding   vector(1024) NOT NULL,
    PRIMARY KEY (tenant_id, thread_id)
);
CREATE INDEX memory_episodes_user ON memory_episodes (tenant_id, user_id);

-- Procedural memory: standing instructions managers give the copilot.
CREATE TABLE procedures (
    tenant_id     text NOT NULL REFERENCES tenants (id),
    id            uuid NOT NULL DEFAULT gen_random_uuid(),
    topic         text NOT NULL,
    instruction   text NOT NULL,
    recorded_at   timestamptz NOT NULL DEFAULT now(),
    superseded_at timestamptz,
    PRIMARY KEY (tenant_id, id)
);
CREATE UNIQUE INDEX procedures_current ON procedures (tenant_id, topic)
    WHERE superseded_at IS NULL;

-- Right to erasure: turns still in Kafka from before this time are dropped
-- when they arrive, so a late message can't bring an erased guest back. The
-- user id is stored hashed, since this row outlives the guest's data.
CREATE TABLE memory_erasures (
    tenant_id text NOT NULL REFERENCES tenants (id),
    user_hash text NOT NULL,
    erased_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, user_hash)
);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['conversation_turns', 'memory_facts', 'memory_episodes',
                             'procedures', 'memory_erasures'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY tenant_isolation ON %I '
                       'USING (tenant_id = current_setting(''app.tenant_id'', true))', t);
    END LOOP;
END $$;

-- A background worker serves every tenant, one transaction each, so it needs
-- the list of tenant ids, which RLS hides from app_user. This returns the ids
-- and nothing else.
CREATE FUNCTION tenant_ids() RETURNS SETOF text
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public
    AS 'SELECT id FROM tenants ORDER BY id';
