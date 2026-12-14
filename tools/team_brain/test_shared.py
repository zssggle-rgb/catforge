"""Integration tests run only against the disposable CI service."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

from brain import Brain, BrainError, Target
from retire import Batch, retirement_sql

PORT = os.environ.get("CATFORGE_CI_TEST_PG_PORT")


@unittest.skipUnless(PORT and os.environ.get("GITHUB_ACTIONS") == "true", "requires disposable PG16")
class SharedDatabaseTests(unittest.TestCase):
    @classmethod
    def admin(cls, query, db="postgres"):
        subprocess.run(["psql", "-Xqw", "-h", "127.0.0.1", "-p", PORT, "-U", "postgres",
                        "-d", db, "-v", "ON_ERROR_STOP=1"], check=True, input=query, text=True,
                       env={"PATH": os.environ["PATH"], "PGPASSWORD": "catforge-disposable"})

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cluster = str(uuid.uuid4())
        cls.brains = {}
        for category in ("freezer", "tv"):
            b = Brain(Target(category, tmp.name, "/bin/true", "external-pg16",
                             int(PORT), 26331, "default", shared_cluster=cluster))
            cls.brains[category] = b
            path = Path(tmp.name) / "cluster-credentials" / category
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"ci-{category}")
            path.chmod(0o600)
            name = b.shared_name
            cls.admin(f"""
                CREATE ROLE {name} LOGIN PASSWORD 'ci-{category}';
                CREATE DATABASE {name} OWNER {name};
                REVOKE CONNECT ON DATABASE {name} FROM PUBLIC;
                COMMENT ON DATABASE {name} IS 'catforge:{cluster}:{category}';
            """)
            cls.admin("CREATE EXTENSION vector;", name)

    def test_transaction_rechecks_before_and_after(self):
        b = self.brains["tv"]
        def h(s):
            return hashlib.sha256(s.encode()).hexdigest()
        slug = "sources/catforge-tv-market-current"
        b.sql("""
            CREATE TABLE pages (id int PRIMARY KEY, source_id text DEFAULT 'default', slug text,
                                deleted_at timestamp, compiled_truth text, frontmatter jsonb);
            CREATE TABLE links (id int PRIMARY KEY, from_page_id int, to_page_id int,
                                origin_page_id int, link_source text, context text);
            CREATE TABLE page_versions (page_id int, compiled_truth text);
            CREATE TABLE raw_data (page_id int);
            CREATE TABLE files (page_id int);
            CREATE TABLE timeline_entries (page_id int);
            CREATE TABLE tags (page_id int);
        """)
        b.sql(f"INSERT INTO pages(id,slug,compiled_truth) VALUES (0,'{slug}','live')")
        groups = []
        for i in (1, 2, 3):
            key = h(str(i))
            tag = "catforge-market-" + key[:24]
            groups.append(Batch(key, "tv-market", tag, h(key), 1, 1, h(h(str(i))), h(h("edge"))))
            b.sql(f"""
                INSERT INTO pages(id,slug,compiled_truth,frontmatter)
                    VALUES ({i},'sources/catforge-tv-market-{key}-batch-x',E'# title\\n\\n{i}',
                    '{{"catforge_node_id":"demo"}}');
                INSERT INTO links VALUES ({i},{i},{i},NULL,'{tag}','edge');
                INSERT INTO page_versions VALUES (0,'{{"batch":"{key}","manifest_sha256":"{h(key)}"}}');
            """)
        def command(apply):
            return retirement_sql("default", {slug: h("live")}, groups, apply=apply)
        b.sql(command(False))
        for insert, undo in [
            ("INSERT INTO tags VALUES (3)", "DELETE FROM tags"),
            ("INSERT INTO links VALUES (4,1,3,NULL,'foreign','x')", "DELETE FROM links WHERE id=4"),
            ("UPDATE pages SET compiled_truth='drift' WHERE id=0",
             "UPDATE pages SET compiled_truth='live' WHERE id=0"),
            ("UPDATE links SET context='changed' WHERE id=2", "UPDATE links SET context='edge' WHERE id=2"),
        ]:
            b.sql(insert)
            with self.assertRaises(BrainError):
                b.sql(command(True))
            b.sql(undo)
            self.assertEqual(b.sql("SELECT count(*) FROM pages"), "4")
        b.sql(command(True))
        b.sql(retirement_sql("default", {slug: h("live")}, groups, apply=False, recovered=True))
        self.assertEqual(b.sql("SELECT id FROM pages ORDER BY id"), "0\n1\n2")
        self.assertEqual(b.sql("SELECT id FROM links ORDER BY id"), "1\n2")

    def test_real_database_isolation(self):
        for category, b in self.brains.items():
            b.check_shared()
            b.sql(f"CREATE TABLE probe AS SELECT '{category}'::text AS name")
        for category, b in self.brains.items():
            self.assertEqual(b.sql("SELECT name FROM probe"), category)
        freezer = self.brains["freezer"]
        self.assertEqual(freezer.sql("SELECT has_database_privilege('cf_tv','CONNECT')"), "f")
        self.admin("GRANT CONNECT ON DATABASE cf_tv TO cf_freezer")
        try:
            with self.assertRaises(BrainError):
                freezer.check_shared()
        finally:
            self.admin("REVOKE CONNECT ON DATABASE cf_tv FROM cf_freezer")
        freezer.check_shared()
