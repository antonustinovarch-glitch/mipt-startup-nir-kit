import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import GOOD

from nirkit import build


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _build(self, deck):
        res = build.build(GOOD, deck=deck, out=self.tmp / f"deck_{deck}")
        text = res["md"].read_text(encoding="utf-8")
        self.assertEqual(res["missing"], [])
        self.assertTrue(text.startswith('---\ntitle: "Пример-Сверка"'))
        if shutil.which("pandoc"):
            self.assertTrue(res["pptx"] and res["pptx"].exists() and res["pptx"].stat().st_size > 0)
        else:
            self.assertIsNone(res["pptx"])
        return text

    def test_team_deck(self):
        text = self._build("team")
        for title in ("# Паспорт проекта", "# Проблема", "# CustDev", "# Гипотеза проекта",
                      "# Рынок и экономика", "# Журнал решений"):
            self.assertIn(title, text)
        self.assertNotIn("# Роль и задачи", text)
        self.assertNotIn("не заполнен", text)

    def test_personal_deck(self):
        text = self._build("personal")
        self.assertIn('subtitle: "Студент А, ДИП:', text)
        self.assertIn("| H1 | 12,1 мин |", text)
        self.assertIn("| ИИ-ассистент в IDE |", text)
        self.assertIn("mermaid", text)
        self.assertNotIn("не заполнен", text)

    def test_missing_files_and_quotes(self):
        proj = self.tmp / "p"
        proj.mkdir()
        (proj / "00_passport.md").write_text('# Паспорт\n\n- Название проекта: Проект "Кавычки"\n', encoding="utf-8")
        res = build.build(proj, deck="team", out=self.tmp / "d")
        self.assertIn("01", res["missing"])
        self.assertIn('title: "Проект \\"Кавычки\\""', res["md"].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
