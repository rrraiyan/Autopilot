-- When Pause was pressed on a run that is at work ('' when it wasn't). The engine reads it with its next sign of life, within a
-- minute, and answers with the status 'paused'. Work that only waits is paused at once.
ALTER TABLE episodes ADD COLUMN pause TEXT NOT NULL DEFAULT '';
ALTER TABLE videos ADD COLUMN pause TEXT NOT NULL DEFAULT '';
