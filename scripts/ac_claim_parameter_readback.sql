-- Run with psql -XqAt -v ON_ERROR_STOP=1 -v period=2026-10 in an isolated output directory.
-- The relation page points to both endpoints. Each query starts at a different end of the join.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
\o stored.jsonl
SELECT json_build_object('slug', slug, 'model_code', frontmatter->>'model_code', 'body', compiled_truth)
FROM pages WHERE source_id='default' AND deleted_at IS NULL
  AND (slug LIKE 'analysis/ac-claim-param-' || :'period' || '-%' OR slug LIKE 'analysis/ac-claim-spec-' || :'period' || '-%');
\o outgoing.tsv
SELECT r.slug || chr(9) || f.slug
FROM pages r JOIN links edge ON edge.from_page_id=r.id JOIN pages f ON f.id=edge.to_page_id
WHERE r.source_id='default' AND f.source_id='default' AND r.deleted_at IS NULL AND f.deleted_at IS NULL
  AND (r.slug LIKE 'analysis/ac-claim-param-' || :'period' || '-%' OR r.slug LIKE 'analysis/ac-claim-spec-' || :'period' || '-%');
\o incoming.tsv
SELECT f.slug || chr(9) || r.slug
FROM pages f JOIN links backlink ON backlink.to_page_id=f.id JOIN pages r ON backlink.from_page_id=r.id
WHERE f.source_id='default' AND r.source_id='default' AND f.deleted_at IS NULL AND r.deleted_at IS NULL
  AND (r.slug LIKE 'analysis/ac-claim-param-' || :'period' || '-%' OR r.slug LIKE 'analysis/ac-claim-spec-' || :'period' || '-%');
\o
COMMIT;
