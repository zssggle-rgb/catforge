"""Integration tests run only against the disposable CI service."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

from brain import Brain, BrainError, Target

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
