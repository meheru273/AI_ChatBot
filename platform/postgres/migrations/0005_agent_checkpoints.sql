-- Durable agent threads (phase 5): LangGraph's Postgres checkpointer.
--
-- The checkpointer creates and migrates its own tables (`setup()`), so it
-- gets a schema of its own, owned by the application role, rather than
-- CREATE rights on `public`. Its connections set search_path=agent.
--
-- These tables have no tenant_id column, so RLS doesn't apply. Isolation
-- comes from the thread id instead, which always starts with the tenant
-- ("banchan:..."), and from the fact that only the copilot's server code
-- reads them.

CREATE SCHEMA IF NOT EXISTS agent AUTHORIZATION app_user;
