import datetime as dt
import re
import shutil
import unittest

from helpers import BAD, GOOD, ROOT, TODAY, FAKE_KEY, copy_example

from nirkit import checks


def static_codes():
    """Коды Pxx, для которых в checks.py есть статическая проверка."""
    src = (ROOT / "nirkit" / "checks.py").read_text(encoding="utf-8")
    return sorted(set(re.findall(r'Finding\("(P\d\d)"', src)))


class ExamplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # bad: файлы изменены после срока (2026-12-01); good: до срока (2026-12-10)
        cls.bad_dir = copy_example(BAD, dt.date(2026, 12, 14))
        cls.good_dir = copy_example(GOOD, dt.date(2026, 12, 5))
        cls.bad = checks.run_all(cls.bad_dir, today=TODAY)
        cls.good = checks.run_all(cls.good_dir, today=TODAY)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.bad_dir.parent, ignore_errors=True)
        shutil.rmtree(cls.good_dir.parent, ignore_errors=True)

    def test_codes_are_found(self):
        codes = static_codes()
        self.assertGreaterEqual(len(codes), 20, codes)

    def test_every_code_triggers_on_bad(self):
        found = {f.code for f in self.bad}
        for code in static_codes():
            with self.subTest(code=code):
                self.assertIn(code, found)

    def test_no_code_triggers_on_good(self):
        found = {f.code: f for f in self.good}
        for code in static_codes():
            with self.subTest(code=code):
                self.assertNotIn(code, found, found.get(code))

    def test_good_has_no_errors(self):
        self.assertEqual([f for f in self.good if f.level == checks.ERROR], [])

    def _has(self, code, level, file, text):
        return any(f.code == code and f.level == level and f.file == file and text in f.message for f in self.bad)

    def test_bad_specific_defects(self):
        cases = [
            ("P10", checks.ERROR, "04_product_hypothesis.md", "похоже на требование"),
            ("P07", checks.ERROR, "04_product_hypothesis.md", "после замера"),
            ("P17", checks.WARN, "04_product_hypothesis.md", "до окончания срока"),
            ("P17", checks.ERROR, "07_personal_hypothesis.md", "результата нет"),
            ("P20", checks.ERROR, "00_passport.md", "TAM не совпадает"),
            ("P02", checks.ERROR, "05_economics.md", "без источника"),
            ("P04", checks.ERROR, "02_custdev.md", "В реестре 3 интервью"),
            ("P04", checks.WARN, "02_custdev.md", "одного канала"),
            ("P15", checks.WARN, "02_custdev.md", "связаны с автором"),
            ("P03", checks.ERROR, "06_role.md", "без проверяемого артефакта"),
            ("P08", checks.ERROR, "11_architecture.md", "Нет схемы"),
            ("P08", checks.ERROR, "11_architecture.md", "интеграции"),
            ("P01", checks.ERROR, "10_results.md", "Будущее время"),
            ("P12", checks.ERROR, "01_problem.md", "И7"),
            ("P18", checks.ERROR, "notes.txt", "секрет"),
            ("P19", checks.INFO, ".", "после срока"),
        ]
        for c in cases:
            with self.subTest(case=c):
                self.assertTrue(self._has(*c), c)

    def test_report_never_contains_secret_value(self):
        report = checks.to_markdown(self.bad, self.bad_dir, today=TODAY)
        self.assertNotIn(FAKE_KEY, report)
        self.assertIn("Дата: 2026-12-14", report)

    def test_summary_counts(self):
        by = checks.summary(self.good)
        self.assertTrue(all(e == 0 and w == 0 for e, w in by.values()), by)


class RegressionTest(unittest.TestCase):
    def setUp(self):
        self.dir = copy_example(GOOD, dt.date(2026, 12, 5))

    def tearDown(self):
        shutil.rmtree(self.dir.parent, ignore_errors=True)

    def test_generated_deck_and_readme_are_not_project_docs(self):
        (self.dir / "deck_team.md").write_text("# Колода\n\n- TAM 999 млрд ₽\n- <...>\n", encoding="utf-8")
        (self.dir / "README.md").write_text("# Заметки\n\n- SAM 1 трлн\n", encoding="utf-8")
        pr = checks.Project(self.dir)
        self.assertEqual(sorted(pr.docs), [f"{i:02d}" for i in range(14)])
        fs = checks.run_all(self.dir, today=TODAY)
        self.assertFalse([f for f in fs if f.code in ("P00", "P02", "P20")], fs)

    def test_dates_and_ids_are_not_economics_numbers(self):
        p = self.dir / "12_decision_log.md"
        p.write_text(p.read_text(encoding="utf-8") +
                     "\n- 2026-12-06: пересчитали TAM после И9, см. 05_economics.md и https://example.com/x1\n",
                     encoding="utf-8")
        fs = checks.run_all(self.dir, today=TODAY)
        self.assertFalse([f for f in fs if f.code in ("P02", "P20")], fs)

    def test_economics_mismatch_in_any_file(self):
        p = self.dir / "03_value_competitors.md"
        p.write_text(p.read_text(encoding="utf-8") + "\n- CAC 50 000 ₽\n", encoding="utf-8")
        fs = checks.run_all(self.dir, today=TODAY)
        self.assertTrue(any(f.code == "P20" and f.file == p.name and "CAC" in f.message for f in fs))

    def test_template_status_is_not_filled(self):
        p = self.dir / "04_product_hypothesis.md"
        s = p.read_text(encoding="utf-8").replace("- Статус: подтверждена",
                                                  "- Статус: не начата | идёт | подтверждена | опровергнута")
        p.write_text(s, encoding="utf-8")
        fs = checks.run_all(self.dir, today=TODAY)
        self.assertTrue(any(f.code == "P10" and "статус" in f.message for f in fs), fs)

    def test_future_tense_allowed_in_decisions_section(self):
        p = self.dir / "10_results.md"
        s = p.read_text(encoding="utf-8").replace("- Поиск переплат", "- Запустим платный пилот в январе\n- Поиск переплат")
        p.write_text(s, encoding="utf-8")
        fs = checks.run_all(self.dir, today=TODAY)
        self.assertFalse([f for f in fs if f.code == "P01"], fs)

    def test_threshold_fixed_after_measurement(self):
        p = self.dir / "04_product_hypothesis.md"
        s = p.read_text(encoding="utf-8").replace("- Порог зафиксирован: 2026-09-25", "- Порог зафиксирован: 2026-11-29")
        p.write_text(s, encoding="utf-8")
        fs = checks.run_all(self.dir, today=TODAY)
        self.assertTrue(any(f.code == "P07" for f in fs))

    def test_confirmed_before_deadline_depends_on_today(self):
        early = checks.run_all(self.dir, today=dt.date(2026, 11, 29))
        self.assertTrue(any(f.code == "P17" and "04_" in f.file for f in early))


if __name__ == "__main__":
    unittest.main()
