"""The README and examples/ stay true to the real run they quote, and nothing private gets committed."""

import json
import pathlib
import re
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
EXAMPLE_ROWS = REPO / "examples" / "dentist-austin-tx.json"


def readme_json_blocks():
    text = (REPO / "README.md").read_text(encoding="utf-8")
    return [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", text, flags=re.S)]


class ExamplesTest(unittest.TestCase):
    def test_example_rows_have_the_full_stable_column_set(self):
        rows = json.loads(EXAMPLE_ROWS.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 5)
        columns = list(rows[0])
        self.assertEqual(len(columns), 73)
        for row in rows:
            self.assertEqual(list(row), columns)  # one column tuple on every row
            self.assertEqual(row["source"], "OpenStreetMap")
            self.assertIn("OpenStreetMap contributors", row["attribution"])

    def test_only_role_or_company_mailboxes_are_published(self):
        rows = json.loads(EXAMPLE_ROWS.read_text(encoding="utf-8"))
        mailboxes = sorted(e.split("@")[0] for row in rows for e in (row["emails"] or []))
        self.assertEqual(mailboxes, ["contact", "info", "riverside", "smile"])
        self.assertTrue(all(row["email_guess"] is None for row in rows))

    def test_readme_example_row_is_copied_from_the_real_rows(self):
        rows = {row["name"]: row for row in json.loads(EXAMPLE_ROWS.read_text(encoding="utf-8"))}
        shown = [block for block in readme_json_blocks() if "lead_score" in block]
        self.assertEqual(len(shown), 1)
        real = rows[shown[0]["name"]]
        for key, value in shown[0].items():
            self.assertEqual(value, real[key], key)

    def test_quickstart_compiles_and_reads_the_token_from_the_environment(self):
        source = (REPO / "examples" / "quickstart.py").read_text(encoding="utf-8")
        compile(source, "quickstart.py", "exec")
        self.assertIn('os.environ["APIFY_TOKEN"]', source)
        self.assertIn('"flash_scraper/local-business-leads"', source)
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        code = source[source.index("import os"):]
        self.assertIn(code.strip(), readme)  # the README shows exactly this code
        self.assertLessEqual(len(code.strip().splitlines()), 10)


class HygieneTest(unittest.TestCase):
    # Character classes keep these patterns from matching this file itself.
    TOKEN = re.compile(r"apify_ap[i]_[A-Za-z0-9]{10,}")
    LOCAL_PATH = re.compile(r"/U[s]ers/|/hom[e]/[a-z]|[C]:\\U[s]ers")

    def test_no_tokens_or_local_paths_in_tracked_text(self):
        suffixes = {".py", ".md", ".json", ".toml", ".txt", ".cfg", ""}
        offenders = []
        for path in REPO.rglob("*"):
            if not path.is_file() or ".git" in path.parts or path.suffix not in suffixes:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if self.TOKEN.search(text) or self.LOCAL_PATH.search(text):
                offenders.append(path.relative_to(REPO).as_posix())
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
