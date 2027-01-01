-- A show's storyline: the chat it grew from, the season the writers planned (JSON, from the engine), and where it stands:
-- '' none, 'wanted' being planned or changed, 'draft' waiting for the owner's yes, 'approved' episodes follow it, 'failed' could not be planned.
ALTER TABLE shows ADD COLUMN talk TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN season TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN season_status TEXT NOT NULL DEFAULT '';
-- What the owner wants changed in it; whose keys plan it; when it was last asked for, so an answer to an older wish is not taken for the newest; what went wrong.
ALTER TABLE shows ADD COLUMN season_note TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN season_by TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN season_asked TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN season_error TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN season_length INTEGER NOT NULL DEFAULT 8;
-- How good the show looks: a key from src/autopilot/looks.json, '' as it always was.
ALTER TABLE shows ADD COLUMN level TEXT NOT NULL DEFAULT '';
-- Which step of the storyline an episode is (0: none), and what really happened in it, for the writers of the next ones (JSON).
ALTER TABLE episodes ADD COLUMN step INTEGER NOT NULL DEFAULT 0;
ALTER TABLE episodes ADD COLUMN memory TEXT NOT NULL DEFAULT '';
-- A chat that is still going on. show: '' for a new show, else the show that gets a storyline. answers: JSON {question: answer}.
CREATE TABLE story_chats (
  id TEXT PRIMARY KEY, show TEXT NOT NULL DEFAULT '', answers TEXT NOT NULL DEFAULT '{}', created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
