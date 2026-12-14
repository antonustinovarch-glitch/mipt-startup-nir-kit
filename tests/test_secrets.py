import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import BAD, GOOD, FAKE_KEY

from nirkit.secrets import scan_secrets


class SecretsTest(unittest.TestCase):
    def test_finds_fake_key_in_bad(self):
        hits = scan_secrets(BAD)
        self.assertIn(("notes.txt", 2, "ключ OpenAI-подобного API"), hits)

    def test_never_returns_value(self):
        for hit in scan_secrets(BAD):
            for part in hit:
                self.assertNotIn("sk-test", str(part))
                self.assertNotIn(FAKE_KEY, str(part))

    def test_good_is_clean(self):
        self.assertEqual(scan_secrets(GOOD), [])

    def test_risky_files_and_patterns(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            (tmp / ".env").write_text("X=1\n", encoding="utf-8")
            (tmp / "a.py").write_text('password = "hunter22"\nprint(1)\n', encoding="utf-8")
            (tmp / "b.md").write_text("ключ AKIA" + "A" * 16 + "\n", encoding="utf-8")
            (tmp / "c.bin").write_text('password = "hunter22"\n', encoding="utf-8")
            hits = scan_secrets(tmp)
            self.assertIn((".env", 0, "файл .env"), hits)
            self.assertIn(("a.py", 1, "присвоение секрета"), hits)
            self.assertIn(("b.md", 1, "ключ AWS"), hits)
            self.assertFalse([h for h in hits if h[0] == "c.bin"])
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
