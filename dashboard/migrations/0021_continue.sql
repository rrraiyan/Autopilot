-- What a run has made so far (JSON, from the engine): the recording, the scenes, which AI did what, and the files the page plays.
ALTER TABLE videos ADD COLUMN parts TEXT NOT NULL DEFAULT '';
-- Set by Continue and Redo the voice: {"video": the one to go on with, "redo": "voice" or ""}. '' for an ordinary run.
ALTER TABLE topics ADD COLUMN resume TEXT NOT NULL DEFAULT '';
