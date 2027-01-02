-- A series is a chain of stories. shows.season holds the newest one; the ones before it stay here as they were when it took their place.
-- first: the number of its first episode, which no other story of the show shares.
CREATE TABLE story_arcs (
  show TEXT NOT NULL, first INTEGER NOT NULL, season TEXT NOT NULL, ended_at TEXT NOT NULL, PRIMARY KEY (show, first));
-- 1: what is being planned is the next story, or another one in place of a suggestion; 0: a change to the one that is there.
ALTER TABLE shows ADD COLUMN season_next INTEGER NOT NULL DEFAULT 0;
-- What the owner already knows they want in the story after this one.
ALTER TABLE shows ADD COLUMN next_wish TEXT NOT NULL DEFAULT '';
