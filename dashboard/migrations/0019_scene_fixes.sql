-- The scenes of a finished explainer a person marked as good while looking through them: a JSON list of scene numbers.
ALTER TABLE videos ADD COLUMN shots_ok TEXT NOT NULL DEFAULT '[]';
-- When the cloud was last given an explainer asked for by hand, so one that can't start doesn't hold up the others.
ALTER TABLE topics ADD COLUMN make_now_tried TEXT NOT NULL DEFAULT '';
