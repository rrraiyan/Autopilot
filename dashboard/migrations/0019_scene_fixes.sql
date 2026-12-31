-- The scenes of a finished explainer a person marked as good while looking through them: a JSON list of scene numbers.
ALTER TABLE videos ADD COLUMN shots_ok TEXT NOT NULL DEFAULT '[]';
