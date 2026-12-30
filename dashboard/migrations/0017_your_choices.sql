-- What the owner decides by hand, on top of what runs by itself.
-- Explainer subjects of their own, beside the ones the engine has a folder for. hidden: removed, but topics already lined up are still made.
CREATE TABLE subjects (slug TEXT PRIMARY KEY, name TEXT NOT NULL, about TEXT NOT NULL DEFAULT '', audience TEXT NOT NULL DEFAULT '',
  style TEXT NOT NULL DEFAULT '', hidden INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
-- Who asked for this explainer to be made now ('' the owner, 'invite:<name>' a teammate) when GitHub could not be told at once; NULL when nobody waits.
ALTER TABLE topics ADD COLUMN make_now_by TEXT;
-- An episode idea to look up on the web before it is written, and what was found: '' not looked up, else a JSON list of {fact, source}.
ALTER TABLE episodes ADD COLUMN research INTEGER NOT NULL DEFAULT 0;
ALTER TABLE episodes ADD COLUMN facts TEXT NOT NULL DEFAULT '';
-- Automatic episodes: the weekdays (1 Monday to 7 Sunday, e.g. '1,4'; '' is off), whose keys they use, and the last day one was started.
ALTER TABLE shows ADD COLUMN auto_days TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN auto_by TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN auto_last TEXT NOT NULL DEFAULT '';
-- Start the first of the ideas now being written, for this person; NULL when nobody asked.
ALTER TABLE shows ADD COLUMN start_first TEXT;
