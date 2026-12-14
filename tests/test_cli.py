import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import BAD, GOOD, FAKE_KEY

from nirkit import cli


def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(list(argv))
    return code, buf.getvalue()


class CliTest(unittest.TestCase):
    def test_similar_self(self):
        code, out = run("similar", str(GOOD), str(GOOD))
        self.assertEqual(code, 0)
        self.assertIn("100%", out)
        self.assertIn("P15", out)

    def test_similar_different(self):
        code, out = run("similar", str(GOOD / "04_product_hypothesis.md"), str(BAD / "04_product_hypothesis.md"))
        self.assertEqual(code, 0)
        self.assertNotIn("P15", out)

    def test_similar_empty(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            code, out = run("similar", str(tmp), str(GOOD))
            self.assertIn("Мало текста", out)
        finally:
            shutil.rmtree(tmp)

    def test_check_strict(self):
        code, out = run("check", str(BAD), "--strict", "--today", "2026-12-14")
        self.assertEqual(code, 1)
        self.assertNotIn(FAKE_KEY, out)
        self.assertEqual(run("check", str(BAD), "--today", "2026-12-14")[0], 0)
        code, out = run("check", str(GOOD), "--strict", "--today", "2026-12-14")
        self.assertEqual(code, 0, out)
        self.assertNotIn("## Ошибка", out)

    def test_init_and_list(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            code, out = run("init", str(tmp / "p"), "--personal")
            self.assertEqual(code, 0)
            names = sorted(p.name[:2] for p in (tmp / "p").glob("*.md"))
            self.assertEqual(names, ["06", "07", "08", "09", "10", "11", "13"])
        finally:
            shutil.rmtree(tmp)
        code, out = run("list")
        self.assertIn("qg-hypothesis", out)

    def test_prompt_to_file(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            out_file = tmp / "p.txt"
            code, _ = run("prompt", "qg-economics", str(BAD), "--extra", str(BAD / "notes.txt"), "--out", str(out_file))
            self.assertEqual(code, 0)
            text = out_file.read_text(encoding="utf-8")
            self.assertIn("05_economics.md", text)
            self.assertNotIn(FAKE_KEY, text)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
