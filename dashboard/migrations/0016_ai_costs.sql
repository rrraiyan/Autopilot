-- What every AI call cost, for the live cost log: the charge in US dollars (empty when the price isn't known), whether it is
-- an estimate from the price list or the service's own figure, what the call used (tokens, characters, seconds, images) and
-- whose work it was ('' the owner, 'invite:<name>' a teammate).
ALTER TABLE ai_log ADD COLUMN usd REAL;
ALTER TABLE ai_log ADD COLUMN estimated INTEGER;
ALTER TABLE ai_log ADD COLUMN used TEXT NOT NULL DEFAULT '';
ALTER TABLE ai_log ADD COLUMN person TEXT NOT NULL DEFAULT '';
CREATE INDEX ai_log_person ON ai_log (person, at);

-- Which AI services each person's engine has a key for (service names only, never the keys), so the AIs page can show which
-- picks will work.
CREATE TABLE ai_keys (person TEXT PRIMARY KEY, services TEXT NOT NULL DEFAULT '[]', seen_at TEXT NOT NULL);

-- The last Improve shots request on a video: what was asked (moving shots and described changes), its price when asked, who
-- asked, and how it went. The offer itself (each shot's picture, line and price) travels in the video's metadata.
ALTER TABLE videos ADD COLUMN improve TEXT NOT NULL DEFAULT '';
