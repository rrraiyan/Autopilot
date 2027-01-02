-- Publishing is a choice of its own. Approving says a video is good; a row in posts says it goes out, where in the show's
-- queue, or at which time picked by hand.
ALTER TABLE posts ADD COLUMN place INTEGER NOT NULL DEFAULT 0;     -- order in the show's queue; 0 was never picked, so it is never uploaded
ALTER TABLE posts ADD COLUMN fixed INTEGER NOT NULL DEFAULT 0;     -- 1: goes out at its own time, not at the show's publishing times
ALTER TABLE posts ADD COLUMN cut TEXT NOT NULL DEFAULT '';         -- the stored file that was picked; another version is not sent
ALTER TABLE shows ADD COLUMN publish TEXT NOT NULL DEFAULT 'auto'; -- auto: approved videos join the queue | pick: only what someone adds
-- Videos approved before this were approved for their quality, not picked for YouTube. They stay approved, out of the queue.
DELETE FROM posts WHERE status = 'scheduled';
-- The comedy's working title makes way for its name; the engine writes it into the show's own file at its next run.
UPDATE shows SET name = 'কী একটা অবস্থা', settings_dirty = 1 WHERE slug = 'bangla-comedy' AND name LIKE 'সাতটার Meeting%';
