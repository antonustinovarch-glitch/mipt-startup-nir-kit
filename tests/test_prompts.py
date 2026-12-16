import unittest

from helpers import BAD, GOOD, FAKE_KEY, ROOT

from nirkit import prompts


class PromptsTest(unittest.TestCase):
    def test_all_prompts_load(self):
        ps = prompts.all_prompts()
        files = sorted(p.stem for p in (ROOT / "prompts").glob("*/*.md"))
        self.assertEqual(sorted(ps), files)
        for pid, p in ps.items():
            with self.subTest(prompt=pid):
                self.assertEqual(p["id"], p["path"].stem)
                self.assertTrue(p.get("title"))
                self.assertIsInstance(p.get("files"), list)
                self.assertIsInstance(p.get("problem"), list)
                self.assertIn(p["kind"], ("qg", "assist"))
                self.assertTrue(p["body"])
                self.assertNotIn("---", p["body"].splitlines()[0])
                if p["kind"] == "qg":
                    self.assertIn("{{МАТЕРИАЛЫ}}", p["body"])

    def test_redact(self):
        text = f'обычная строка\napi_key = "{FAKE_KEY}"\ntoken: ghp_{"a" * 36}\nконец'
        out = prompts.redact(text)
        self.assertNotIn(FAKE_KEY, out)
        self.assertNotIn("ghp_", out)
        self.assertEqual(out.splitlines()[0], "обычная строка")
        self.assertEqual(out.count("[строка удалена: похоже на секрет]"), 2)

    def test_build_messages(self):
        p = prompts.all_prompts()["qg-economics"]
        msgs = prompts.build_messages(p, project=GOOD)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertIn("===== ФАЙЛ: 05_economics.md =====", msgs[1]["content"])
        self.assertNotIn("{{МАТЕРИАЛЫ}}", msgs[1]["content"])
        self.assertNotIn("deck_", msgs[1]["content"])
        paste = prompts.as_paste(msgs)
        self.assertTrue(paste.startswith(msgs[0]["content"]))

    def test_missing_file_and_extra_redacted(self):
        p = prompts.all_prompts()["qg-role"]
        msgs = prompts.build_messages(p, project=BAD, extra_files=[BAD / "notes.txt"])
        body = msgs[1]["content"]
        self.assertIn("===== ДОПОЛНИТЕЛЬНО: notes.txt =====", body)
        self.assertNotIn(FAKE_KEY, body)

    def test_user_input(self):
        p = prompts.all_prompts()["slide-text"]
        msgs = prompts.build_messages(p, user_input="Текст про сверку")
        self.assertIn("Текст про сверку", msgs[1]["content"])


if __name__ == "__main__":
    unittest.main()


class MaxCharsTest(unittest.TestCase):
    def test_truncation_reports_dropped_files(self):
        import io, tempfile, contextlib
        from pathlib import Path
        from nirkit import prompts
        with tempfile.TemporaryDirectory() as d:
            Path(d, "00_a.md").write_text("а" * 500, encoding="utf-8")
            Path(d, "05_economics.md").write_text("б" * 500, encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                text = prompts.materials(d, ["*"], max_chars=600)
            self.assertIn("не попали", text)
            self.assertIn("05_economics.md", err.getvalue())
            full = prompts.materials(d, ["*"], max_chars=5000)
            self.assertIn("ФАЙЛ: 05_economics.md", full)
