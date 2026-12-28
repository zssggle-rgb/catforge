import unittest
from .boards import missing


class BoardCoverageTests(unittest.TestCase):
    def test_only_installed_categories_without_product_board(self):
        entries = [dict(category_code="TV", board={"path":"signed"}), dict(category_code="NEW")]
        self.assertEqual(missing(entries, {"TV","NEW"}), {"NEW"})
        for bad in (entries[:1], entries + entries):
            with self.assertRaises(ValueError):
                missing(bad, {"TV","NEW"})
