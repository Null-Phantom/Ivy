-- Phase 6: Persistent checkpoints, idempotency ledger, and user-controlled memory tables.

CREATE TABLE IF NOT EXISTS task_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    parent_checkpoint_id TEXT,
    step_index INTEGER NOT NULL DEFAULT 0,
    lifecycle_state TEXT NOT NULL,
    state_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_task_checkpoints_thread
    ON task_checkpoints (thread_id, checkpoint_ns, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_task_checkpoints_task
    ON task_checkpoints (task_id, created_at DESC);

CREATE TABLE IF NOT EXISTS task_checkpoint_writes (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    write_task_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    channel TEXT NOT NULL,
    value_type TEXT NOT NULL,
    value_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, write_task_id, idx)
);

CREATE TABLE IF NOT EXISTS idempotency_ledger (
    idempotency_key TEXT PRIMARY KEY,
    tool_name TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL,
    result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_idempotency_task ON idempotency_ledger (task_id);

CREATE TABLE IF NOT EXISTS memory_records (
    memory_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    memory_key TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata_json TEXT,
    source TEXT NOT NULL,
    user_confirmed INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memory_records_category
    ON memory_records (category, updated_at DESC);

CREATE TABLE IF NOT EXISTS memory_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    memory_enabled INTEGER NOT NULL DEFAULT 1,
    capture_conversation_history INTEGER NOT NULL DEFAULT 1,
    capture_task_history INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

ALTER TABLE approval_audit_log ADD COLUMN payload_hash TEXT;
ALTER TABLE approval_audit_log ADD COLUMN payload_json TEXT;

