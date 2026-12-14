import tempfile
import unittest
from pathlib import Path

from helpers import GOOD

from nirkit import mdparse as md

SAMPLE = """# Заголовок

<!-- комментарий
на две строки: - Скрыто: да -->

- Название проекта: Пример
* Ссылка: https://example.com/a:b
- Пусто: <...>

## Таблица

| ID | Дата | Запись |
|---|---|---|
| И1 | 2026-09-02 | https://example.com/1 |
| И2 | | |

```mermaid
# не заголовок
```

## На слайд

- первый
- <подсказка>
"""


class MdparseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "00_x.md"
        self.tmp.write_text(SAMPLE, encoding="utf-8")
        self.doc = md.load(self.tmp)

    def test_sections(self):
        titles = [s.title for s in self.doc.sections]
        self.assertEqual(titles, ["", "Заголовок", "Таблица", "На слайд"])
        self.assertEqual(self.doc.section("на слайд")[0].level, 2)

    def test_fields(self):
        f = md.fields(self.doc.body())
        self.assertEqual(f["название проекта"], "Пример")
        self.assertEqual(f["ссылка"], "https://example.com/a:b")
        self.assertTrue(md.is_empty(f["пусто"]))
        self.assertNotIn("скрыто", f)

    def test_tables(self):
        t = md.tables(self.doc.section("Таблица")[0].text)
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0][0], {"ID": "И1", "Дата": "2026-09-02", "Запись": "https://example.com/1"})
        self.assertEqual(t[0][1]["Запись"], "")

    def test_empty_and_hints(self):
        for v in ("", "  ", "<...>", "...", "…", "ГГГГ-ММ-ДД", "<ссылка>.", "—"):
            self.assertTrue(md.is_empty(v), v)
        self.assertFalse(md.is_empty("12 мин"))
        self.assertTrue(md.has_hint("- <подсказка>"))
        self.assertFalse(md.has_hint("a --> b"))

    def test_dates_and_bullets(self):
        self.assertEqual(md.dates("с 2026-10-01 по 2026-11-30"), ["2026-10-01", "2026-11-30"])
        self.assertEqual(md.bullets(self.doc.section("На слайд")[0].text), ["первый", "<подсказка>"])

    def test_good_registry(self):
        cd = md.load(GOOD / "02_custdev.md")
        reg = [r for t in md.tables(cd.body()) for r in t if "Канал поиска" in r]
        self.assertEqual(len(reg), 9)
        self.assertEqual(len({r["Канал поиска"] for r in reg}), 3)


if __name__ == "__main__":
    unittest.main()
