-- Idempotent PostgreSQL schema for VendorGuard AI

CREATE TABLE IF NOT EXISTS submissions (
    id UUID PRIMARY KEY,
    parent_submission_id UUID NULL REFERENCES submissions(id),
    country VARCHAR(8) NOT NULL DEFAULT 'IN',
    legal_name TEXT NOT NULL,
    normalized_legal_name TEXT NOT NULL,
    contact_name TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    contact_phone TEXT NOT NULL,
    gstin VARCHAR(15) NOT NULL,
    pan VARCHAR(10) NOT NULL,
    bank_holder_name TEXT NOT NULL,
    normalized_bank_holder_name TEXT NOT NULL,
    account_fingerprint CHAR(64) NOT NULL,
    account_last4 VARCHAR(4) NOT NULL,
    ifsc VARCHAR(11) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY,
    submission_id UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    expected_type VARCHAR(32) NOT NULL,
    classified_type VARCHAR(32) NULL,
    original_filename TEXT NOT NULL,
    mime_type VARCHAR(128) NOT NULL,
    byte_size BIGINT NOT NULL CHECK (byte_size >= 0),
    sha256 CHAR(64) NOT NULL,
    storage_path TEXT NULL,
    extraction_status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    classification_confidence DOUBLE PRECISION NULL,
    page_count INT NOT NULL DEFAULT 0 CHECK (page_count >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id UUID PRIMARY KEY,
    submission_id UUID NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    status VARCHAR(24) NOT NULL CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED')),
    current_stage VARCHAR(48) NOT NULL,
    graph_version VARCHAR(32) NOT NULL,
    policy_version VARCHAR(32) NOT NULL,
    llm_model TEXT NOT NULL,
    decision VARCHAR(24) NULL CHECK (decision IS NULL OR decision IN ('APPROVED', 'PENDING', 'REJECTED')),
    decision_summary TEXT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ NULL,
    error_code VARCHAR(64) NULL
);

CREATE TABLE IF NOT EXISTS run_events (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    sequence_no INT NOT NULL CHECK (sequence_no >= 1),
    event_type VARCHAR(48) NOT NULL,
    stage VARCHAR(48) NOT NULL,
    status VARCHAR(24) NOT NULL,
    safe_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, sequence_no)
);

CREATE TABLE IF NOT EXISTS extracted_fields (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    field_name VARCHAR(64) NOT NULL,
    value_masked TEXT NULL,
    normalized_hash CHAR(64) NULL,
    confidence DOUBLE PRECISION NOT NULL,
    page_number INT NULL,
    evidence_excerpt TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS check_results (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    check_code VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL CHECK (status IN ('PASS', 'FAIL', 'UNKNOWN', 'NOT_APPLICABLE')),
    severity VARCHAR(24) NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'PENDING', 'BLOCKING')),
    message TEXT NOT NULL,
    submitted_value_masked TEXT NULL,
    extracted_value_masked TEXT NULL,
    similarity_score DOUBLE PRECISION NULL,
    document_id UUID NULL REFERENCES documents(id) ON DELETE SET NULL,
    page_number INT NULL,
    evidence_excerpt TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS decisions (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL UNIQUE REFERENCES workflow_runs(id) ON DELETE CASCADE,
    decision VARCHAR(24) NOT NULL CHECK (decision IN ('APPROVED', 'PENDING', 'REJECTED')),
    policy_version VARCHAR(32) NOT NULL,
    reason_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
    corrective_actions JSONB NOT NULL DEFAULT '[]'::jsonb,
    summary TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS vendors (
    id UUID PRIMARY KEY,
    source_submission_id UUID NOT NULL REFERENCES submissions(id),
    legal_name TEXT NOT NULL,
    normalized_legal_name TEXT NOT NULL,
    gstin VARCHAR(15) NOT NULL UNIQUE,
    pan VARCHAR(10) NOT NULL,
    account_fingerprint CHAR(64) NOT NULL,
    account_last4 VARCHAR(4) NOT NULL,
    ifsc VARCHAR(11) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'APPROVED',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS blocklist_entries (
    id UUID PRIMARY KEY,
    match_type VARCHAR(24) NOT NULL CHECK (match_type IN ('PAN', 'GSTIN', 'LEGAL_NAME')),
    match_value_normalized TEXT NOT NULL,
    reason_code VARCHAR(64) NOT NULL,
    reason TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS notifications (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    channel VARCHAR(24) NOT NULL CHECK (channel IN ('IN_APP', 'SMTP')),
    recipient_masked TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status VARCHAR(24) NOT NULL CHECK (status IN ('QUEUED', 'SENT', 'DELIVERED', 'FAILED')),
    provider_message_id TEXT NULL,
    failure_code VARCHAR(64) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    attempted_at TIMESTAMPTZ NULL,
    delivered_at TIMESTAMPTZ NULL,
    UNIQUE (run_id, channel)
);

CREATE INDEX IF NOT EXISTS idx_submissions_created_at ON submissions (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_decision_started ON workflow_runs (decision, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_run_events_run_seq ON run_events (run_id, sequence_no);
CREATE INDEX IF NOT EXISTS idx_vendors_pan ON vendors (pan);
CREATE INDEX IF NOT EXISTS idx_vendors_account_fp ON vendors (account_fingerprint);
CREATE UNIQUE INDEX IF NOT EXISTS idx_blocklist_active_key
    ON blocklist_entries (match_type, match_value_normalized)
    WHERE active = TRUE;
