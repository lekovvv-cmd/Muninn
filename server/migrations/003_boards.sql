INSERT INTO spaces(id,name) VALUES ('shared','Общая доска');
INSERT INTO groups(space_id,title,x,y) VALUES ('shared','Недавние',0,0);
CREATE TABLE devices (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 name text NOT NULL, role text NOT NULL CHECK(role IN ('editor','viewer','phone')),
 space_id text NOT NULL REFERENCES spaces(id), invitation text UNIQUE,
 expires timestamptz NOT NULL DEFAULT now()+interval '15 minutes',
 session_hash text UNIQUE, paired timestamptz
);
ALTER TABLE assets ADD COLUMN frame_time real;
CREATE INDEX primary_space ON placements(space_id,is_primary,item_id);
