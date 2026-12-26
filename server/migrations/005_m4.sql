CREATE TABLE layout_history (
    space_id text PRIMARY KEY REFERENCES spaces,
    stamp text NOT NULL,
    moves jsonb NOT NULL
);
ALTER TABLE items ADD COLUMN cover_id uuid REFERENCES assets ON DELETE SET NULL;
ALTER TABLE items ADD COLUMN cover_manual boolean NOT NULL DEFAULT false;
ALTER TABLE assets ADD COLUMN preview_only boolean NOT NULL DEFAULT false;
ALTER TABLE assets ADD COLUMN cover_score real;
ALTER TABLE assets ADD COLUMN aspect real;
CREATE INDEX primary_layout ON placements(space_id,group_id) INCLUDE(x,y) WHERE is_primary;
CREATE INDEX group_lookup ON groups(space_id,lower(title));
CREATE INDEX item_previews ON items(space_id,id) INCLUDE(cover_id) WHERE cover_id IS NOT NULL;
