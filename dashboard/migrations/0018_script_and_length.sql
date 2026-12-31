-- How long an episode is ('' the show's usual length, else seconds such as '120-180'), whether its script waits to be read before
-- it is voiced, the script as the owner reads and changes it (JSON, '' until it is written), and their answer:
-- 0 none yet, 1 approved (changed lines are checked once), 2 voice it as it is.
ALTER TABLE episodes ADD COLUMN length TEXT NOT NULL DEFAULT '';
ALTER TABLE episodes ADD COLUMN review INTEGER NOT NULL DEFAULT 0;
ALTER TABLE episodes ADD COLUMN script TEXT NOT NULL DEFAULT '';
ALTER TABLE episodes ADD COLUMN script_ok INTEGER NOT NULL DEFAULT 0;
-- What a show's episodes do unless one is started with its own choice, and the choices for an episode that waits for its idea (JSON).
ALTER TABLE shows ADD COLUMN length TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN review INTEGER NOT NULL DEFAULT 0;
ALTER TABLE shows ADD COLUMN start_with TEXT NOT NULL DEFAULT '';
