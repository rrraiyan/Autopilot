-- The rule book: what the writers have learned from the people who run the shows. One book per show (its slug), and one for the
-- explainers ('explainers').
-- heard: everything a person said that may hold a lesson, kept until the learning step has read it.
CREATE TABLE heard (id INTEGER PRIMARY KEY, book TEXT NOT NULL,
  ref TEXT NOT NULL DEFAULT '',  -- what it was said about: e:<episode>, t:<explainer topic>, s:<show>
  author TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,  -- comment|good|bad|rejected|again|edit|title
  text TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT NOT NULL DEFAULT '');
CREATE INDEX heard_waiting ON heard (book, read_at);
CREATE INDEX heard_ref ON heard (ref);
CREATE TABLE rules (id INTEGER PRIMARY KEY, book TEXT NOT NULL,
  step TEXT NOT NULL DEFAULT 'script',  -- script|voice|pictures|acting: only script rules are followed so far
  text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'on',  -- on|off|waiting (a suggestion that needs a person's yes)
  source TEXT NOT NULL DEFAULT 'learned',  -- learned|typed (written or reworded by a person: the AI can't replace it)
  author TEXT NOT NULL DEFAULT '', ref TEXT NOT NULL DEFAULT '', because TEXT NOT NULL DEFAULT '',  -- whose words it comes from
  replaced_by INTEGER NOT NULL DEFAULT 0, doubt TEXT NOT NULL DEFAULT '', since TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX rules_book ON rules (book, status);
-- The rules one episode or explainer was written with, in the words they had then.
CREATE TABLE rules_used (ref TEXT NOT NULL, rule INTEGER NOT NULL, text TEXT NOT NULL, used_at TEXT NOT NULL, PRIMARY KEY (ref, rule));
-- What the judges gave the script, on average (0 to 10).
ALTER TABLE episodes ADD COLUMN score REAL;

-- What people said before there was a rule book. Approvals are left out: many only meant "go on", not "more like this".
INSERT INTO heard (book, ref, author, kind, text, created_at)
  SELECT book, ref, author, kind, text, created_at FROM (
    SELECT e.series AS book, 'e:' || e.id AS ref, c.author AS author, 'comment' AS kind, c.text AS text, c.created_at AS created_at
      FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series <> ''
    UNION ALL SELECT CASE WHEN a.ref LIKE 't:%' THEN 'explainers' ELSE substr(a.ref, 3) END, a.ref, a.author, 'comment', a.text, a.created_at
      FROM activity a WHERE a.kind = 'comment' AND (a.ref LIKE 't:%' OR a.ref LIKE 's:%')
    UNION ALL SELECT 'explainers', 't:' || v.topic_id, '', CASE d.action WHEN 'reject' THEN 'rejected' ELSE 'title' END,
        CASE d.action WHEN 'reject' THEN d.note ELSE '"' || d.before || '" became "' || d.after || '"' END, d.created_at
      FROM decisions d JOIN videos v ON v.id = CAST(d.ref AS INTEGER)
      WHERE d.kind = 'video' AND ((d.action = 'reject' AND d.note <> '') OR (d.action = 'edit' AND d.note = 'title'))
    UNION ALL SELECT e.series, 'e:' || e.id, '', 'again', substr(d.note, instr(d.note, ': ') + 2), d.created_at
      FROM decisions d JOIN episodes e ON e.id = d.ref
      WHERE d.kind = 'episode' AND d.action = 'reject' AND d.note LIKE 'new script asked by %: %' AND e.series <> ''
  ) ORDER BY created_at;

-- The explainers' learned rules, one line each, become the first rules of their book.
WITH RECURSIVE line(one, rest) AS (
  SELECT '', value || char(10) FROM settings WHERE key = 'learned_notes'
  UNION ALL SELECT substr(rest, 1, instr(rest, char(10)) - 1), substr(rest, instr(rest, char(10)) + 1) FROM line WHERE rest <> '')
INSERT INTO rules (book, text, since, created_at)
  SELECT 'explainers', substr(ltrim(trim(replace(one, char(13), '')), '-* '), 1, 240), strftime('%Y-%m-%dT%H:%M:%fZ'), strftime('%Y-%m-%dT%H:%M:%fZ')
  FROM line WHERE length(ltrim(trim(replace(one, char(13), '')), '-* ')) > 3 LIMIT 12;
DELETE FROM settings WHERE key = 'learned_notes';
