ALTER TABLE jobs ADD COLUMN metrics jsonb NOT NULL DEFAULT '{}',
 ADD COLUMN boot uuid, ADD COLUMN queued double precision;
ALTER TABLE extractions ADD COLUMN cache_key text, ADD COLUMN organization jsonb;
CREATE INDEX extraction_cache ON extractions(cache_key) WHERE cache_key IS NOT NULL;
CREATE TABLE heartbeat (singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 updated timestamptz NOT NULL DEFAULT now(), status text NOT NULL);
ALTER TABLE items ADD COLUMN embedding real[];
