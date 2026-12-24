CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;
CREATE INDEX IF NOT EXISTS title_terms ON items USING gin (lower(title) public.gin_trgm_ops);
CREATE INDEX IF NOT EXISTS page_order ON items(space_id,created_at DESC,id);
CREATE INDEX IF NOT EXISTS group_members ON placements(group_id,item_id);
CREATE INDEX IF NOT EXISTS viewport ON placements(space_id,x,y) WHERE is_primary;
CREATE INDEX IF NOT EXISTS needs_vector ON items(space_id,created_at DESC) WHERE embedding IS NULL AND state IN ('manual','ready');
CREATE TABLE preferences (space_id text PRIMARY KEY REFERENCES spaces, automatic boolean NOT NULL DEFAULT true);
INSERT INTO preferences VALUES ('personal',true);
ALTER TABLE items ADD COLUMN origin_info jsonb NOT NULL DEFAULT '{}';
ALTER TABLE items ADD COLUMN preparing boolean NOT NULL DEFAULT false;
CREATE INDEX pending_media ON items(created_at) WHERE preparing;
CREATE TABLE grouping_history (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,space_id text NOT NULL REFERENCES spaces,group_id uuid NOT NULL REFERENCES groups,old_parent uuid,new_parent uuid,old_title text,new_title text, undone boolean NOT NULL DEFAULT false);

ALTER TABLE groups ADD COLUMN version int NOT NULL DEFAULT 1;
ALTER TABLE grouping_history ADD COLUMN old_pin boolean NOT NULL DEFAULT false;
