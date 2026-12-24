CREATE TABLE spaces (
 id text PRIMARY KEY, owner_id text NOT NULL DEFAULT 'local', name text NOT NULL,
 revision bigint NOT NULL DEFAULT 1
);
INSERT INTO spaces(id,name) VALUES ('personal','Личное'),('demo','Демо');
CREATE TABLE items (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), space_id text NOT NULL REFERENCES spaces,
 author_id text NOT NULL DEFAULT 'local', kind text NOT NULL DEFAULT 'note',
 title text NOT NULL, source_url text, raw_text text,
 state text NOT NULL, revision int NOT NULL DEFAULT 1, input_revision int NOT NULL DEFAULT 1,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), deleted_at timestamptz,
 provider text NOT NULL, fields jsonb NOT NULL DEFAULT '{}', search tsvector, proposal text,
 UNIQUE(space_id,id)
);
CREATE INDEX recent ON items(space_id,created_at DESC);
CREATE INDEX content ON items USING gin(search);
CREATE TABLE assets (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), item_id uuid NOT NULL REFERENCES items ON DELETE CASCADE,
 storage_key text NOT NULL UNIQUE, mime text NOT NULL, size int NOT NULL, sha256 text NOT NULL,
 seq int NOT NULL, UNIQUE(item_id,seq)
);
CREATE INDEX identical ON assets(sha256);
CREATE TABLE requests (
 space_id text NOT NULL, idempotency_key text NOT NULL, payload_hash text NOT NULL,
 result_item_id uuid NOT NULL, PRIMARY KEY(space_id,idempotency_key),
 FOREIGN KEY(space_id,result_item_id) REFERENCES items(space_id,id) ON DELETE CASCADE
);
CREATE TABLE groups (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), space_id text NOT NULL REFERENCES spaces, parent_id uuid,
 title text NOT NULL, x float NOT NULL, y float NOT NULL, pinned boolean NOT NULL DEFAULT false,
 UNIQUE(space_id,id), UNIQUE(space_id,title),
 FOREIGN KEY(space_id,parent_id) REFERENCES groups(space_id,id)
);
INSERT INTO groups(space_id,title,x,y) SELECT id,'Недавние',0,0 FROM spaces;
CREATE TABLE placements (
 space_id text NOT NULL, item_id uuid NOT NULL, group_id uuid NOT NULL,
 x float NOT NULL, y float NOT NULL, pinned boolean NOT NULL DEFAULT false,
 version int NOT NULL DEFAULT 1, is_primary boolean NOT NULL DEFAULT true, manual boolean NOT NULL DEFAULT false,
 PRIMARY KEY(item_id,group_id),
 FOREIGN KEY(space_id,item_id) REFERENCES items(space_id,id) ON DELETE CASCADE,
 FOREIGN KEY(space_id,group_id) REFERENCES groups(space_id,id)
);
CREATE UNIQUE INDEX one_primary ON placements(item_id) WHERE is_primary;
CREATE TABLE extractions (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 item_id uuid NOT NULL REFERENCES items ON DELETE CASCADE, input_revision int NOT NULL,
 schema_version int NOT NULL, provider text NOT NULL, model text NOT NULL, result_json jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE corrections (
 item_id uuid NOT NULL REFERENCES items ON DELETE CASCADE, field_path text NOT NULL,
 value_json jsonb NOT NULL, revision int NOT NULL, author_id text NOT NULL DEFAULT 'local',
 PRIMARY KEY(item_id,field_path)
);
CREATE TABLE ingredients (
 item_id uuid NOT NULL REFERENCES items ON DELETE CASCADE, canonical_id text NOT NULL,
 raw_name text NOT NULL, role text NOT NULL, amount_text text, evidence_ref text
);
CREATE INDEX composition ON ingredients(canonical_id,role,item_id);
CREATE TABLE jobs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), item_id uuid NOT NULL REFERENCES items ON DELETE CASCADE,
 input_revision int NOT NULL, stage text NOT NULL DEFAULT 'extract', attempts int NOT NULL DEFAULT 0,
 lease_id uuid, lease_until timestamptz, state text NOT NULL DEFAULT 'queued', error_code text,
 available_at timestamptz NOT NULL DEFAULT now(), UNIQUE(item_id,input_revision,stage)
);
CREATE INDEX ready_jobs ON jobs(state,lease_until,available_at);
CREATE TABLE trash (storage_key text PRIMARY KEY);
