-- What a person asked to change in single scenes and lines of a finished episode (JSON, src/scenes.ts), until the engine has taken it.
ALTER TABLE episodes ADD COLUMN fixes TEXT NOT NULL DEFAULT '';
