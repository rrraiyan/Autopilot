-- What an episode has made so far (stages, scenes, recordings, pictures, which AI did what), sent by the engine while it works.
ALTER TABLE episodes ADD COLUMN parts TEXT NOT NULL DEFAULT '';
-- The one part to make again when it goes on: voices, voices:<character>, drawing or shorts. Empty: just go on.
ALTER TABLE episodes ADD COLUMN redo TEXT NOT NULL DEFAULT '';
-- Which AIs did a show's own work (writing it, its storyline, ideas), and why its last ideas could not be made.
ALTER TABLE shows ADD COLUMN parts TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN ideas_error TEXT NOT NULL DEFAULT '';
