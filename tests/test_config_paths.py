import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import kakeibo.cli as cli
from kakeibo.categorize import (
    add_rule,
    load_categories,
    load_rules,
    save_categories,
    save_rules,
)
from kakeibo.db import resolve_db_path
from kakeibo.paths import resolve_path


class ConfigPathTest(unittest.TestCase):
    def test_resolve_path_expands_home_and_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"HOME": tmp, "KAKEIBO_TEST_ROOT": tmp}):
                self.assertEqual(
                    resolve_path("~/config/categories.toml"),
                    Path(tmp) / "config" / "categories.toml",
                )
                self.assertEqual(
                    resolve_db_path("$KAKEIBO_TEST_ROOT/nested/data.db"),
                    (Path(tmp) / "nested" / "data.db").resolve(),
                )
                self.assertTrue((Path(tmp) / "nested").is_dir())

    def test_rules_and_categories_load_from_custom_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            config.mkdir()
            (config / "rules.toml").write_text(
                '[[rule]]\nkeyword = "salary"\ncategory = "給与"\n',
                encoding="utf-8",
            )
            (config / "categories.toml").write_text(
                'expense = ["食費"]\nincome = ["給与"]\nneutral = ["振替"]\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"KAKEIBO_TEST_ROOT": tmp}):
                rules = load_rules("$KAKEIBO_TEST_ROOT/config/rules.toml")
                categories = load_categories("$KAKEIBO_TEST_ROOT/config/categories.toml")
            self.assertEqual(rules[0].category, "給与")
            self.assertIn("食費", categories["expense"])

    def test_rule_and_category_saves_create_parent_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            rules_path = Path(tmp) / "new" / "rules" / "rules.toml"
            add_rule(rules_path, "salary", "給与")
            self.assertTrue(rules_path.is_file())
            save_rules(rules_path, load_rules(rules_path))
            self.assertEqual(load_rules(rules_path)[0].category, "給与")

            categories_path = Path(tmp) / "new" / "categories" / "categories.toml"
            save_categories(categories_path, ["食費"], ["給与"], ["振替"])
            self.assertTrue(categories_path.is_file())
            self.assertIn("食費", load_categories(categories_path)["expense"])

    def test_cli_uses_environment_defaults_and_explicit_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "KAKEIBO_DB": str(Path(tmp) / "env.db"),
                "KAKEIBO_RULES": str(Path(tmp) / "env-rules.toml"),
                "KAKEIBO_CATEGORIES": str(Path(tmp) / "env-categories.toml"),
            }
            with patch.dict(os.environ, env), patch.object(cli, "cmd_list") as cmd:
                cli.main(["list"])
                args = cmd.call_args.args[0]
                self.assertEqual(
                    (args.db, args.rules, args.categories),
                    (env["KAKEIBO_DB"], env["KAKEIBO_RULES"], env["KAKEIBO_CATEGORIES"]),
                )

            with patch.object(cli, "cmd_list") as cmd:
                cli.main([
                    "--db", "explicit.db",
                    "--rules", "explicit-rules.toml",
                    "--categories", "explicit-categories.toml",
                    "list",
                ])
                args = cmd.call_args.args[0]
                self.assertEqual(
                    (args.db, args.rules, args.categories),
                    ("explicit.db", "explicit-rules.toml", "explicit-categories.toml"),
                )


if __name__ == "__main__":
    unittest.main()
