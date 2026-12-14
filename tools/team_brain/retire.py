"""Bounded transaction for a single verified, superseded business graph."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Batch:
    key: str
    graph: str
    tag: str
    manifest: str
    nodes: int
    edges: int
    node_hash: str
    edge_hash: str

    def __post_init__(self):
        if (not all(re.fullmatch("[0-9a-f]{64}", v) for v in
                    (self.key, self.manifest, self.node_hash, self.edge_hash))
                or not all(re.fullmatch("[a-z][a-z0-9-]*", v) for v in (self.graph, self.tag))
                or not self.tag.endswith("-" + self.key[:24])
                or any(type(n) is not int or n < 1 for n in (self.nodes, self.edges))):
            raise ValueError("Invalid graph batch proof")


def _hash(expr):
    return f"encode(sha256(convert_to({expr},'UTF8')),'hex')"


def _guard(query, message):
    return f"IF EXISTS ({query}) THEN RAISE EXCEPTION '{message}'; END IF;\n"


def retirement_sql(source, pointers, batches, *, apply, recovered=False):
    """Only validated identifiers, digests and integers enter this transaction.

    An empty or partially deleted batch cannot match the archive. No vacuum, WAL
    manipulation, blanket source delete, or deletion of the current-entry page.
    """
    current, previous, expired = batches
    if (not re.fullmatch("[a-z][a-z0-9_-]*", source)
            or len({b.key[:24] for b in batches}) != 3
            or len({b.graph for b in batches}) != 1 or type(apply) is not bool or (apply and recovered)
            or f"sources/catforge-{current.graph}-current" not in pointers
            or any(not re.fullmatch("sources/catforge-[a-z0-9-]+-current", slug)
                   or not re.fullmatch("[0-9a-f]{64}", h) for slug, h in pointers.items())):
        raise ValueError("Invalid retention scope")
    expected = ",".join(f"('{slug}','{h}')" for slug, h in sorted(pointers.items()))
    check = _guard(f"""
        SELECT 1 FROM (SELECT slug,{_hash('compiled_truth')} AS h FROM pages
        WHERE source_id='{source}' AND deleted_at IS NULL AND slug LIKE 'sources/catforge-%-current') t
        FULL JOIN (VALUES {expected}) AS want(slug,h) USING(slug,h)
        WHERE t.slug IS NULL OR want.slug IS NULL""", "current entry changed")
    for batch in (previous, expired):
        check += _guard(f"""
            SELECT 1 WHERE NOT EXISTS (SELECT FROM page_versions v JOIN pages p ON p.id=v.page_id
              WHERE p.source_id='{source}' AND p.slug='sources/catforge-{batch.graph}-current'
              AND v.compiled_truth LIKE '%"batch":"{batch.key}"%'
              AND v.compiled_truth LIKE '%"manifest_sha256":"{batch.manifest}"%')""", "missing history")
    # Recheck the full canonical row set under lock, including links between facts.
    aggregate = _hash("""string_agg(sig,'' ORDER BY sig COLLATE "C")""")

    def verify(batch):
        node = _hash(r"split_part(btrim(compiled_truth,E'\n\r '),E'\n\n',2)")
        return _guard(f"""
            SELECT 1 FROM (SELECT {node} sig FROM pages
            WHERE source_id='{source}' AND deleted_at IS NULL
            AND slug LIKE 'sources/catforge-{batch.graph}-{batch.key}-%'
            AND frontmatter->>'catforge_node_id' IS NOT NULL) n
            HAVING count(*) <> {batch.nodes} OR {aggregate} IS DISTINCT FROM '{batch.node_hash}'""",
                      "page content mismatch") + _guard(f"""
            SELECT 1 FROM (SELECT {_hash('l.context')} sig FROM links l
            JOIN pages f ON f.id=l.from_page_id JOIN pages t ON t.id=l.to_page_id
            WHERE link_source='{batch.tag}' AND f.source_id='{source}' AND t.source_id='{source}') e
            HAVING count(*) <> {batch.edges} OR {aggregate} IS DISTINCT FROM '{batch.edge_hash}'""",
                      "edge content mismatch")

    check += verify(current) + verify(previous)
    dead = f"""SELECT id FROM pages WHERE source_id='{source}' AND deleted_at IS NULL
               AND slug LIKE 'sources/catforge-{expired.graph}-{expired.key}-%'
               AND frontmatter->>'catforge_node_id' IS NOT NULL"""
    guards = verify(expired)
    guards += _guard(f"""SELECT 1 FROM links WHERE link_source IS DISTINCT FROM '{expired.tag}'
         AND (from_page_id IN ({dead}) OR to_page_id IN ({dead}) OR origin_page_id IN ({dead}))""",
                     "external link")
    for table in ("page_versions", "raw_data", "files", "timeline_entries", "tags"):
        guards += _guard(f"SELECT 1 FROM {table} WHERE page_id IN ({dead})", "attachment " + table)
    if recovered:
        guards = _guard(dead, "retired pages still present") + _guard(
            f"SELECT 1 FROM links WHERE link_source='{expired.tag}'", "retired links still present")
    mutation = f"""
        DELETE FROM links WHERE link_source='{expired.tag}';
        GET DIAGNOSTICS n=ROW_COUNT;
        IF n <> {expired.edges} THEN RAISE EXCEPTION 'unexpected link count'; END IF;
        DELETE FROM pages WHERE id IN ({dead});
        GET DIAGNOSTICS n=ROW_COUNT;
        IF n <> {expired.nodes} THEN RAISE EXCEPTION 'unexpected page count'; END IF;
        {check}
        """ if apply else ""
    lock = ("LOCK TABLE pages,links,page_versions,raw_data,files,timeline_entries,tags "
            "IN SHARE ROW EXCLUSIVE MODE;" if apply else "")
    sql = f"""
        BEGIN ISOLATION LEVEL REPEATABLE READ {'READ WRITE' if apply else 'READ ONLY'};
        SET LOCAL lock_timeout='3s';
        SET LOCAL statement_timeout='90s';
        SET LOCAL search_path=pg_catalog,public;
        {lock}
        DO $maintenance$ DECLARE n bigint; BEGIN
        {check}
        {guards}
        {mutation}
        END $maintenance$;
        {'COMMIT' if apply else 'ROLLBACK'};
    """
    if len(sql.encode()) > 96000:
        raise ValueError("Retention transaction exceeds command budget")
    return sql
