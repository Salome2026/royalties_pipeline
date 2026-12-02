BEGIN;

CREATE TABLE IF NOT EXISTS master_contract_change_drafts (
    isrc TEXT PRIMARY KEY, base_version INTEGER NOT NULL,
    payload_json TEXT NOT NULL, version INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'discarded')),
    updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS master_contract_change_history (
    isrc TEXT NOT NULL, version INTEGER NOT NULL, base_version INTEGER NOT NULL,
    payload_json TEXT NOT NULL, status TEXT NOT NULL,
    updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (isrc, version)
);

INSERT INTO schema_migrations(version, notes)
VALUES ('020_master_contract_change_drafts', 'Proposed changes remain separate from approved contracts until explicit approval.')
ON CONFLICT (version) DO NOTHING;
COMMIT;
