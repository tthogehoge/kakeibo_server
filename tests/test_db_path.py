import tempfile
import unittest
from pathlib import Path

from kakeibo.db import connect, resolve_db_path


class DbPathTest(unittest.TestCase):
    def test_creates_parent_directory_for_nested_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "nested" / "kakeibo.db"
            con = connect(db_path)
            con.execute("INSERT INTO transactions(uid,account,date,description,amount) "
                        "VALUES(?,?,?,?,?)",
                        ("test", "bank", "2026-12-24", "test", 100))
            con.commit()
            con.close()

            self.assertTrue(db_path.is_file())
            check = connect(db_path)
            self.assertEqual(check.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1)
            check.close()

    def test_resolve_db_path_expands_user_directory(self):
        resolved = resolve_db_path("~/kakeibo.db")
        self.assertEqual(resolved, (Path.home() / "kakeibo.db").resolve())


if __name__ == "__main__":
    unittest.main()
