-- PostgreSQL Schema Definition for Law Delegation Platform
-- Compatible with Supabase (port 6543 / 5432) and pgBouncer Transaction Pooling

-- 1. Extensions
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 2. Core Tables
CREATE TABLE IF NOT EXISTS workspaces (
    id VARCHAR(255) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    created_by VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(255) PRIMARY KEY,
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    can_add INTEGER NOT NULL DEFAULT 0,
    can_delete INTEGER NOT NULL DEFAULT 0,
    llm_provider VARCHAR(50),
    llm_api_key_encrypted TEXT,
    llm_model VARCHAR(100),
    llm_base_url TEXT,
    llm_key_preference VARCHAR(50) DEFAULT 'USE_PERSONAL_IF_AVAILABLE',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_llm_credentials (
    id VARCHAR(255) PRIMARY KEY,
    user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider VARCHAR(50) NOT NULL,
    api_key_encrypted TEXT,
    model VARCHAR(100),
    base_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_user_provider UNIQUE (user_id, provider)
);

CREATE TABLE IF NOT EXISTS workspace_memberships (
    id VARCHAR(255) PRIMARY KEY,
    workspace_id VARCHAR(255) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_email VARCHAR(255) NOT NULL,
    role VARCHAR(50) NOT NULL DEFAULT 'member' CHECK(role IN ('owner', 'admin', 'member')),
    status VARCHAR(50) NOT NULL DEFAULT 'active',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_workspace_user_email UNIQUE (workspace_id, user_email)
);

CREATE TABLE IF NOT EXISTS coding_workflows (
    id VARCHAR(255) PRIMARY KEY,
    workspace_id VARCHAR(255) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status VARCHAR(50) NOT NULL DEFAULT 'draft' CHECK(status IN ('draft', 'published', 'archived')),
    draft_definition TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    latest_version INTEGER NOT NULL DEFAULT 0,
    created_by VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS coding_workflow_templates (
    id VARCHAR(255) PRIMARY KEY,
    workspace_id VARCHAR(255) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    slug VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    category VARCHAR(255) NOT NULL DEFAULT 'General',
    status VARCHAR(50) NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'archived')),
    definition_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_by VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(workspace_id, slug)
);

CREATE TABLE IF NOT EXISTS coding_workflow_versions (
    id VARCHAR(255) PRIMARY KEY,
    workflow_id VARCHAR(255) NOT NULL REFERENCES coding_workflows(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    definition_json TEXT NOT NULL,
    definition_hash VARCHAR(255) NOT NULL,
    changelog TEXT NOT NULL DEFAULT '',
    created_by VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(workflow_id, version)
);

CREATE TABLE IF NOT EXISTS dashboards (
    id VARCHAR(255) PRIMARY KEY,
    workspace_id VARCHAR(255) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    prompt TEXT NOT NULL,
    schema TEXT NOT NULL DEFAULT '[]',
    model VARCHAR(255),
    dashboard_type VARCHAR(50) NOT NULL DEFAULT 'campaign',
    workflow_id VARCHAR(255) REFERENCES coding_workflows(id) ON DELETE SET NULL,
    workflow_source VARCHAR(50),
    workflow_version INTEGER,
    workflow_revision INTEGER,
    workflow_definition_json TEXT,
    token_limit INTEGER DEFAULT 2500000,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS threads (
    id VARCHAR(255) PRIMARY KEY,
    user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL DEFAULT 'New conversation',
    provider VARCHAR(50) NOT NULL DEFAULT 'openai',
    provider_thread_id VARCHAR(255),
    model VARCHAR(255),
    dashboard_id VARCHAR(255) REFERENCES dashboards(id) ON DELETE CASCADE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS messages (
    id VARCHAR(255) PRIMARY KEY,
    thread_id VARCHAR(255) NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(50) NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    provider_response_id VARCHAR(255),
    tokens_input INTEGER,
    tokens_output INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS documents (
    id VARCHAR(255) PRIMARY KEY,
    user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workspace_id VARCHAR(255) REFERENCES workspaces(id) ON DELETE CASCADE,
    filename VARCHAR(255) NOT NULL,
    file_path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    content_type VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
    error_message TEXT,
    content_hash VARCHAR(255),
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (workspace_id, filename)
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id VARCHAR(255) PRIMARY KEY,
    document_id VARCHAR(255) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workspace_id VARCHAR(255) REFERENCES workspaces(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    embedding vector,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dashboard_documents (
    dashboard_id VARCHAR(255) NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
    document_id VARCHAR(255) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    coded_values TEXT NOT NULL DEFAULT '{}',
    status VARCHAR(50) NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'completed', 'failed')),
    error_message TEXT,
    error_type VARCHAR(50) CHECK(error_type IN ('API_FAILURE', 'COMPREHENSION_FAILURE', 'EXTRACTION_FAILURE')),
    current_step INTEGER DEFAULT 0,
    total_steps INTEGER DEFAULT 7,
    workflow_trace TEXT,
    workflow_context TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (dashboard_id, document_id)
);

CREATE TABLE IF NOT EXISTS workflow_jobs (
    id VARCHAR(255) PRIMARY KEY,
    dedupe_key TEXT NOT NULL UNIQUE,
    dashboard_id VARCHAR(255) NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
    document_id VARCHAR(255) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workflow_id VARCHAR(255) NOT NULL REFERENCES coding_workflows(id) ON DELETE CASCADE,
    workspace_id VARCHAR(255) REFERENCES workspaces(id) ON DELETE CASCADE,
    source VARCHAR(50) NOT NULL DEFAULT 'draft',
    version INTEGER,
    retry_model TEXT,
    status VARCHAR(50) NOT NULL DEFAULT 'queued' CHECK(status IN ('queued', 'processing', 'completed', 'failed', 'canceled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    payload_json TEXT NOT NULL DEFAULT '{}',
    queued_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    heartbeat_at TIMESTAMP WITH TIME ZONE,
    locked_by TEXT,
    locked_until TIMESTAMP WITH TIME ZONE,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS workspace_llm_credentials (
    id VARCHAR(255) PRIMARY KEY,
    workspace_id VARCHAR(255) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    provider VARCHAR(50) NOT NULL,
    api_key_encrypted TEXT,
    model VARCHAR(100),
    base_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_workspace_provider UNIQUE (workspace_id, provider)
);

CREATE TABLE IF NOT EXISTS model_pricing (
    model_id VARCHAR(255) PRIMARY KEY,
    provider VARCHAR(100) NOT NULL,
    input_cost_per_million DOUBLE PRECISION NOT NULL,
    output_cost_per_million DOUBLE PRECISION NOT NULL,
    cache_read_input_cost_per_million DOUBLE PRECISION,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    source VARCHAR(50) DEFAULT 'default'
);

CREATE TABLE IF NOT EXISTS llm_usage_logs (
    id VARCHAR(255) PRIMARY KEY,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    user_id VARCHAR(255) REFERENCES users(id) ON DELETE SET NULL,
    workspace_id VARCHAR(255) REFERENCES workspaces(id) ON DELETE SET NULL,
    provider VARCHAR(255) NOT NULL,
    model VARCHAR(255) NOT NULL,
    service VARCHAR(255) NOT NULL,
    campaign_id VARCHAR(255) REFERENCES dashboards(id) ON DELETE SET NULL,
    thread_id VARCHAR(255) REFERENCES threads(id) ON DELETE SET NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    calculated_cost DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    key_level_used VARCHAR(50) DEFAULT 'system',
    generation_id VARCHAR(255)
);

-- 3. Defensive Schema Migrations (Safe for existing databases)
ALTER TABLE users ADD COLUMN IF NOT EXISTS llm_key_preference VARCHAR(50) DEFAULT 'USE_PERSONAL_IF_AVAILABLE';
ALTER TABLE llm_usage_logs ADD COLUMN IF NOT EXISTS user_id VARCHAR(255);
ALTER TABLE llm_usage_logs ADD COLUMN IF NOT EXISTS workspace_id VARCHAR(255);
ALTER TABLE llm_usage_logs ADD COLUMN IF NOT EXISTS key_level_used VARCHAR(50) DEFAULT 'system';
ALTER TABLE llm_usage_logs ADD COLUMN IF NOT EXISTS cached_tokens INTEGER DEFAULT 0;
ALTER TABLE llm_usage_logs ADD COLUMN IF NOT EXISTS generation_id VARCHAR(255);
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS model VARCHAR(255);
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS dashboard_type VARCHAR(50) NOT NULL DEFAULT 'campaign';
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS workflow_id VARCHAR(255) REFERENCES coding_workflows(id) ON DELETE SET NULL;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS workflow_source VARCHAR(50);
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS workflow_version INTEGER;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS workflow_revision INTEGER;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS workflow_definition_json TEXT;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS token_limit INTEGER DEFAULT 2500000;
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS created_by VARCHAR(255) DEFAULT 'system';
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS campaign_flow VARCHAR(255) DEFAULT 'RAG Structured Extraction Flow';
ALTER TABLE dashboards ADD COLUMN IF NOT EXISTS is_frozen INTEGER DEFAULT 1;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_text TEXT;
ALTER TABLE dashboard_documents ADD COLUMN IF NOT EXISTS workflow_trace TEXT;
ALTER TABLE dashboard_documents ADD COLUMN IF NOT EXISTS workflow_context TEXT;
ALTER TABLE workspace_memberships ADD COLUMN IF NOT EXISTS role VARCHAR(50) NOT NULL DEFAULT 'member';
ALTER TABLE workspace_memberships ADD COLUMN IF NOT EXISTS status VARCHAR(50) NOT NULL DEFAULT 'active';
ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS created_by VARCHAR(255);

-- 4. Performance Indexes
CREATE INDEX IF NOT EXISTS idx_threads_user_updated ON threads (user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_messages_thread_created ON messages (thread_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON document_chunks (document_id);
CREATE INDEX IF NOT EXISTS idx_documents_user_id ON documents (user_id);
CREATE INDEX IF NOT EXISTS idx_documents_workspace ON documents (workspace_id);
CREATE INDEX IF NOT EXISTS idx_documents_workspace_created ON documents (workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_chunks_workspace ON document_chunks (workspace_id);
CREATE INDEX IF NOT EXISTS idx_dashboards_workspace ON dashboards (workspace_id);
CREATE INDEX IF NOT EXISTS idx_dash_docs_dashboard ON dashboard_documents (dashboard_id);
CREATE INDEX IF NOT EXISTS idx_dash_docs_document ON dashboard_documents (document_id);
CREATE INDEX IF NOT EXISTS idx_workflow_jobs_status ON workflow_jobs (status, queued_at);
CREATE INDEX IF NOT EXISTS idx_workflow_jobs_claim ON workflow_jobs (status, locked_until, queued_at);
CREATE INDEX IF NOT EXISTS idx_workflow_jobs_dashboard ON workflow_jobs (dashboard_id);
CREATE INDEX IF NOT EXISTS idx_workflows_workspace ON coding_workflows (workspace_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_templates_workspace ON coding_workflow_templates (workspace_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_versions_workflow ON coding_workflow_versions (workflow_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_workspace_memberships_ws_email_lower ON workspace_memberships (LOWER(workspace_id), LOWER(user_email));
CREATE INDEX IF NOT EXISTS idx_workspace_memberships_email_status ON workspace_memberships (LOWER(user_email), status);
CREATE INDEX IF NOT EXISTS idx_llm_usage_logs_user_ts ON llm_usage_logs (user_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_llm_usage_logs_ws_ts ON llm_usage_logs (workspace_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_llm_usage_logs_campaign ON llm_usage_logs (campaign_id);
CREATE INDEX IF NOT EXISTS idx_chunks_content_trgm ON document_chunks USING gin (content gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_documents_filename_trgm ON documents USING gin (filename gin_trgm_ops);

-- 5. Row-Level Security (RLS) & PostgREST Hardening
-- Helper expression functions (safe in both Supabase Postgres and vanilla Postgres)
CREATE OR REPLACE FUNCTION public.rls_current_user_id() RETURNS TEXT
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(
        NULLIF(current_setting('app.current_user_id', true), ''),
        NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'
    );
$$;

CREATE OR REPLACE FUNCTION public.rls_current_user_email() RETURNS TEXT
LANGUAGE sql STABLE AS $$
    SELECT LOWER(COALESCE(
        NULLIF(current_setting('app.current_user_email', true), ''),
        NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'email'
    ));
$$;

-- Lock down direct PostgREST access for anon and sensitive backend-only tables
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE users, user_llm_credentials, workspace_llm_credentials, workflow_jobs FROM authenticated;
    END IF;
END $$;

-- Enable RLS on every table in public schema
ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_llm_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE coding_workflows ENABLE ROW LEVEL SECURITY;
ALTER TABLE coding_workflow_templates ENABLE ROW LEVEL SECURITY;
ALTER TABLE coding_workflow_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dashboards ENABLE ROW LEVEL SECURITY;
ALTER TABLE threads ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE dashboard_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE workflow_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_llm_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_pricing ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_usage_logs ENABLE ROW LEVEL SECURITY;

-- Backend-only tables: deny all via PostgREST (service_role / table owner bypasses RLS)
DROP POLICY IF EXISTS rls_users_backend_only ON users;
CREATE POLICY rls_users_backend_only ON users FOR ALL USING (false) WITH CHECK (false);

DROP POLICY IF EXISTS rls_user_llm_creds_backend_only ON user_llm_credentials;
CREATE POLICY rls_user_llm_creds_backend_only ON user_llm_credentials FOR ALL USING (false) WITH CHECK (false);

DROP POLICY IF EXISTS rls_ws_llm_creds_backend_only ON workspace_llm_credentials;
CREATE POLICY rls_ws_llm_creds_backend_only ON workspace_llm_credentials FOR ALL USING (false) WITH CHECK (false);

DROP POLICY IF EXISTS rls_workflow_jobs_backend_only ON workflow_jobs;
CREATE POLICY rls_workflow_jobs_backend_only ON workflow_jobs FOR ALL USING (false) WITH CHECK (false);

-- User-owned tables
DROP POLICY IF EXISTS rls_threads_owner ON threads;
CREATE POLICY rls_threads_owner ON threads FOR ALL
    USING (user_id = public.rls_current_user_id())
    WITH CHECK (user_id = public.rls_current_user_id());

DROP POLICY IF EXISTS rls_messages_owner ON messages;
CREATE POLICY rls_messages_owner ON messages FOR ALL
    USING (user_id = public.rls_current_user_id())
    WITH CHECK (user_id = public.rls_current_user_id());

-- Workspace-scoped tables (active membership required)
DROP POLICY IF EXISTS rls_workspaces_member ON workspaces;
CREATE POLICY rls_workspaces_member ON workspaces FOR SELECT
    USING (
        id = 'ws_system_templates'
        OR EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(workspaces.id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_memberships_self_or_member ON workspace_memberships;
CREATE POLICY rls_memberships_self_or_member ON workspace_memberships FOR SELECT
    USING (
        LOWER(user_email) = public.rls_current_user_email()
        OR EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(workspace_memberships.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_documents_member ON documents;
CREATE POLICY rls_documents_member ON documents FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(documents.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(documents.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_chunks_member ON document_chunks;
CREATE POLICY rls_chunks_member ON document_chunks FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(document_chunks.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(document_chunks.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_dashboards_member ON dashboards;
CREATE POLICY rls_dashboards_member ON dashboards FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(dashboards.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(dashboards.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_dashboard_documents_member ON dashboard_documents;
CREATE POLICY rls_dashboard_documents_member ON dashboard_documents FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM dashboards d
            JOIN workspace_memberships wm ON LOWER(wm.workspace_id) = LOWER(d.workspace_id)
            WHERE d.id = dashboard_documents.dashboard_id
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM dashboards d
            JOIN workspace_memberships wm ON LOWER(wm.workspace_id) = LOWER(d.workspace_id)
            WHERE d.id = dashboard_documents.dashboard_id
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_coding_workflows_member ON coding_workflows;
CREATE POLICY rls_coding_workflows_member ON coding_workflows FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(coding_workflows.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(coding_workflows.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_workflow_templates_member ON coding_workflow_templates;
CREATE POLICY rls_workflow_templates_member ON coding_workflow_templates FOR SELECT
    USING (
        workspace_id = 'ws_system_templates'
        OR EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(coding_workflow_templates.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_workflow_versions_member ON coding_workflow_versions;
CREATE POLICY rls_workflow_versions_member ON coding_workflow_versions FOR SELECT
    USING (
        EXISTS (
            SELECT 1 FROM coding_workflows cw
            JOIN workspace_memberships wm ON LOWER(wm.workspace_id) = LOWER(cw.workspace_id)
            WHERE cw.id = coding_workflow_versions.workflow_id
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_usage_logs_owner_or_member ON llm_usage_logs;
CREATE POLICY rls_usage_logs_owner_or_member ON llm_usage_logs FOR SELECT
    USING (
        user_id = public.rls_current_user_id()
        OR EXISTS (
            SELECT 1 FROM workspace_memberships wm
            WHERE LOWER(wm.workspace_id) = LOWER(llm_usage_logs.workspace_id)
              AND LOWER(wm.user_email) = public.rls_current_user_email()
              AND (wm.status = 'active' OR wm.role = 'owner')
        )
    );

DROP POLICY IF EXISTS rls_model_pricing_read ON model_pricing;
CREATE POLICY rls_model_pricing_read ON model_pricing FOR SELECT
    USING (public.rls_current_user_id() IS NOT NULL);

