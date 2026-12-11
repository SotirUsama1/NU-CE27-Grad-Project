-- CyberScape backend database schema.
-- Phase 3: Database Models & Concurrency Task Queue.
-- PostgreSQL 16 initializes this file from /docker-entrypoint-initdb.d/init.sql on first startup.

-- Robots: fleet members with session affinity and liveness state.
-- sim_time_last_seen: last heartbeat timestamp in SIMULATION time (Gazebo /clock),
-- so liveness timeouts never produce RTF-lag false positives.
CREATE TABLE IF NOT EXISTS robots (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'IDLE',
    current_node TEXT,
    x REAL,
    y REAL,
    yaw REAL,
    sim_time_last_seen DOUBLE PRECISION,
    assigned_mission_id TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Missions: top-level mission records submitted via natural language.
-- plan: the interpreted, grounded intent persisted by the Phase 6 agent
-- worker so failure replans can rebuild the task sequence without re-parsing.
CREATE TABLE IF NOT EXISTS missions (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SUBMITTED',
    plan JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Idempotent upgrade for databases created before the plan column existed.
ALTER TABLE missions ADD COLUMN IF NOT EXISTS plan JSONB;
ALTER TABLE missions ADD COLUMN IF NOT EXISTS idempotency_key TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_missions_idempotency_key ON missions (idempotency_key);

-- Tasks: primitive-level units of work within a mission.
--   prerequisite gating: task N is claimable only when task N-1 is COMPLETED.
--   robot session affinity: claimed tasks are pinned to assigned_robot_id.
--   params: free-form primitive parameters (JSONB).
--   dispatch order: FIFO by created_at (oldest mission first), then sequence.
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
    sequence_order INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    primitive_type TEXT NOT NULL,
    target_node TEXT,
    params JSONB DEFAULT '{}'::jsonb,
    assigned_robot_id TEXT REFERENCES robots(id) ON DELETE SET NULL,
    claimed_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(mission_id, sequence_order)
);

-- Concurrency index: dispatcher sweeps tasks by (status, sequence_order).
CREATE INDEX IF NOT EXISTS idx_tasks_status_seq ON tasks(status, sequence_order);

-- Foreign key lookups.
CREATE INDEX IF NOT EXISTS idx_tasks_mission ON tasks(mission_id);
CREATE INDEX IF NOT EXISTS idx_tasks_robot ON tasks(assigned_robot_id);

-- Backfill fleet profiles before setting defaults, preserving configured profiles.
ALTER TABLE robots ADD COLUMN IF NOT EXISTS robot_type TEXT;
ALTER TABLE robots ADD COLUMN IF NOT EXISTS capabilities JSONB;
UPDATE robots SET robot_type = CASE WHEN lower(id) LIKE 'jackal%' THEN 'jackal' ELSE 'husky' END
    WHERE robot_type IS NULL;
UPDATE robots SET capabilities = CASE WHEN robot_type = 'jackal'
    THEN '["NAVIGATE", "INSPECT", "SCOUT"]'::jsonb ELSE '["NAVIGATE", "CARRY"]'::jsonb END
    WHERE capabilities IS NULL;
ALTER TABLE robots ALTER COLUMN robot_type SET DEFAULT 'husky', ALTER COLUMN robot_type SET NOT NULL;
ALTER TABLE robots ALTER COLUMN capabilities SET DEFAULT '["NAVIGATE", "CARRY"]'::jsonb,
    ALTER COLUMN capabilities SET NOT NULL;
ALTER TABLE robots ADD COLUMN IF NOT EXISTS specs JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS step_key TEXT;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS depends_on JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS required_capability TEXT;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS affinity_group TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_mission_step_key
    ON tasks (mission_id, step_key)
    WHERE step_key IS NOT NULL;

-- C6 D12: the carry capability is CARRY (was TRANSPORT_HEAVY); rename it in rows stored before.
UPDATE robots SET capabilities = (capabilities - 'TRANSPORT_HEAVY') || '["CARRY"]'::jsonb
    WHERE capabilities ? 'TRANSPORT_HEAVY' AND NOT capabilities ? 'CARRY';
UPDATE robots SET capabilities = capabilities - 'TRANSPORT_HEAVY' WHERE capabilities ? 'TRANSPORT_HEAVY';
UPDATE tasks SET required_capability = 'CARRY' WHERE required_capability = 'TRANSPORT_HEAVY';
