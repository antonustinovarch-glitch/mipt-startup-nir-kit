"""Проверки без LLM (quality gate). Каждая проверка привязана к типовой проблеме Pxx из docs/problems.md."""
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path

from . import mdparse as md
from .secrets import scan_secrets

ERROR, WARN, INFO = "ошибка", "внимание", "инфо"

CRITERIA = {
    "Проблема": ["P04", "P12", "P15"],
    "УЦП": ["P05", "P06", "P13"],
    "Гипотеза проекта": ["P07", "P10", "P17"],
    "Роль и задачи": ["P03", "P18", "P19"],
    "Личная гипотеза": ["P09"],
    "Теоретический анализ": ["P21"],
    "Методика": ["P01", "P08", "P14"],
    "Экономика": ["P02", "P20"],
    "Презентация": ["P00", "P22"],
}

FUTURE_RE = re.compile(
    r"\b(будет|будут|будем|планиру\w*|провед[её]м|сделаем|запустим|предстоит|начн[её]тся|собираемся)\b", re.I
)
SYNTH_RE = re.compile(r"(синтет\w*|сгенерирован\w*|mock|stub|заглушк\w*)", re.I)
BAD_SOURCE_RE = re.compile(r"^(допущени\w*|оценка автора|экспертн\w*|предположени\w*|примерно|по опыту|-|—)$", re.I)
REQ_RE = re.compile(r"(≥|≤|>=|<=|не менее|не более|не ниже|не выше|0\s?% ошибок|100\s?%)")
LINK_RE = re.compile(r"(https?://|\.md\b|\.ipynb\b|\.py\b|\.xlsx\b|\.pdf\b|\b[0-9a-f]{7,40}\b|#\d+)")
HYP_ID_RE = re.compile(r"\b(H\d+|ЛГ\d+)\b")
INTERVIEW_ID_RE = re.compile(r"\bИ\d+\b")


@dataclass
class Finding:
    code: str
    level: str
    file: str
    message: str
    fix: str = ""


class Project:
    def __init__(self, root):
        self.root = Path(root)
        self.docs = {}
        for p in sorted(self.root.glob("*.md")):
            if re.match(r"\d\d_", p.name):  # только файлы шаблона 00_…13_, без deck_*.md, README.md
                self.docs[p.name[:2]] = md.load(p)

    def get(self, num):
        return self.docs.get(num)


def run_all(root, today=None, deadline=None):
    pr = Project(root)
    today = today or dt.date.today()
    out = []
    for fn in (
        check_placeholders, check_future_tense, check_economics, check_role, check_custdev,
        check_baseline_and_competitors, check_payer, check_hypotheses, check_personal_link,
        check_architecture, check_synthetic, check_problem_sources, check_theory, check_slides,
    ):
        out += fn(pr, today)
    out += check_deadline(pr, deadline)
    out += [Finding("P18", ERROR, f, f"Похоже на секрет ({kind}), строка {line}",
                    "Удалите из материалов, перевыпустите ключ или пароль. Доступ комиссии — через отдельную учётную запись.")
            for f, line, kind in scan_secrets(pr.root)]
    return out


# ---------------------------------------------------------------- P00

def check_placeholders(pr, today):
    out = []
    for d in pr.docs.values():
        n = sum(1 for l in d.body().splitlines() if md.has_hint(l))
        if n:
            out.append(Finding("P00", WARN, d.name, f"Не заполнено полей-подсказок: {n}",
                               "Замените строки вида <...> своими данными или удалите раздел, если он к вам не относится."))
    return out


# ---------------------------------------------------------------- P01

def check_future_tense(pr, today):
    out = []
    res = pr.get("10")
    if res:
        # «Что меняем в проекте» — решения на будущее, там будущее время допустимо
        lines = [l for s in res.sections if not s.title.lower().startswith("что меняем") for l in s.lines]
        for line in lines:
            if FUTURE_RE.search(line) and not line.startswith("#"):
                out.append(Finding("P01", ERROR, res.name, f"Будущее время в результатах: «{line.strip()[:90]}»",
                                   "В результатах — только то, что уже измерено. Планы перенесите в 09_methodology.md."))
        rows = [r for t in md.tables(res.body()) for r in t]
        measured = [r for r in rows if not md.is_empty(r.get("Результат", ""))]
        if rows and not measured:
            out.append(Finding("P01", ERROR, res.name, "Нет ни одного измеренного результата",
                               "Проведите хотя бы один замер по своей методике и приложите сырые данные."))
    met = pr.get("09")
    if met:
        for s in met.section("Что уже сделано"):
            for b in md.bullets(s.text):
                if FUTURE_RE.search(b):
                    out.append(Finding("P01", WARN, met.name, f"«Что уже сделано» в будущем времени: «{b[:90]}»",
                                       "Опишите, что уже запущено и на скольких объектах."))
    return out


# ---------------------------------------------------------------- P02

NUM_RE = re.compile(r"\d[\d\s]*(?:[.,]\d+)?")


def _nums(text):
    return {re.sub(r"\s", "", n).replace(",", ".").rstrip(".") for n in NUM_RE.findall(text or "")}


ECON_TOKENS = {"tam": "TAM", "sam": "SAM", "som": "SOM", "cac": "CAC", "ltv": "LTV"}
# Не числа экономики: ссылки, даты, имена файлов, ID интервью и гипотез.
ECON_NOISE_RE = re.compile(r"https?://\S+|\b20\d\d-\d\d-\d\d\b|\b[\w.-]+\.(?:md|xlsx|csv|ipynb|py|pdf)\b"
                           r"|\b(?:И|H|ЛГ|P)\d+\b")


def _econ_nums(line, token):
    """Числа из ячейки таблицы (или строки), где упомянут показатель, без дат, ссылок и ID."""
    cells = [c for c in line.split("|") if re.search(rf"\b{token}\b", c)]
    return _nums(ECON_NOISE_RE.sub(" ", " ".join(cells)))


def check_economics(pr, today):
    out = []
    eco = pr.get("05")
    if not eco:
        return [Finding("P02", WARN, "05_economics.md", "Файла экономики нет", "Скопируйте шаблон 05_economics.md.")]
    rows = [r for t in md.tables(eco.body()) for r in t if "Ключ" in r]
    declared = {}
    for r in rows:
        key, val, src = r.get("Ключ", ""), r.get("Значение", ""), r.get("Источник", "")
        if md.is_empty(val):
            continue
        declared[key.lower()] = val
        if md.is_empty(src) or BAD_SOURCE_RE.match(src.strip()):
            out.append(Finding("P02", ERROR, eco.name, f"Допущение «{r.get('Допущение', key)}» = {val} без источника",
                               "Укажите интервью (И3), замер, прайс конкурента или отраслевой отчёт со ссылкой."))
    for key, token in ECON_TOKENS.items():
        if key not in declared:
            continue
        want = _nums(declared[key])
        for d in pr.docs.values():
            if d is eco:
                continue
            for line in d.body().splitlines():
                got = _econ_nums(line, token) if re.search(rf"\b{token}\b", line) else set()
                if got and not (got & want):
                    out.append(Finding("P20", ERROR, d.name,
                                       f"{token} не совпадает с 05_economics.md ({declared[key]}): «{line.strip()[:90]}»",
                                       "Одна модель во всех документах: исправьте число или обновите 05_economics.md."))
    return out


# ---------------------------------------------------------------- P03

def check_role(pr, today):
    out = []
    role = pr.get("06")
    pas = pr.get("00")
    if pas:
        repo = md.fields(pas.body()).get("репозиторий и выданный доступ (read / reporter)", "")
        if md.is_empty(repo):
            out.append(Finding("P03", ERROR, pas.name, "Не указан репозиторий и выданный доступ",
                               "Выдайте комиссии доступ Read (GitHub) или Reporter (GitLab) к сроку сдачи материалов."))
    if not role:
        return out
    rows = [r for t in md.tables(role.body()) for r in t if "Артефакт (ссылка)" in r]
    filled = [r for r in rows if not md.is_empty(r.get("Задача", ""))]
    if not filled:
        out.append(Finding("P03", ERROR, role.name, "Нет ни одного артефакта роли",
                           "Добавьте коммиты, PR, документы, таблицы — каждый со ссылкой."))
    for r in filled:
        art = r.get("Артефакт (ссылка)", "")
        if md.is_empty(art) or not LINK_RE.search(art) or re.search(r"покажу|на защите", art, re.I):
            out.append(Finding("P03", ERROR, role.name, f"Задача «{r['Задача'][:60]}» без проверяемого артефакта",
                               "Дайте ссылку на коммит, PR или документ. «Покажу на защите» не засчитывается."))
        if md.is_empty(r.get("Гипотеза", "")):
            out.append(Finding("P03", WARN, role.name, f"Задача «{r['Задача'][:60]}» не связана с гипотезой",
                               "Укажите, какую гипотезу (H1, ЛГ1) проверяет или обеспечивает задача."))
    f = md.fields(role.body())
    if md.is_empty(f.get("другие авторы в репозитории и их роль", "")):
        out.append(Finding("P03", INFO, role.name, "Не описаны другие авторы в репозитории",
                           "Если в истории коммитов есть другие аккаунты или ИИ-агенты, объясните их роль."))
    return out


# ---------------------------------------------------------------- P04, P15

def check_custdev(pr, today):
    out = []
    cd = pr.get("02")
    if not cd:
        return [Finding("P04", ERROR, "02_custdev.md", "Нет файла CustDev", "Скопируйте шаблон 02_custdev.md.")]
    reg = [r for t in md.tables(cd.body()) for r in t if "Канал поиска" in r]
    reg = [r for r in reg if not md.is_empty(r.get("Роль респондента", "")) or not md.is_empty(r.get("Дата", ""))]
    n = len(reg)
    if n < 5:
        out.append(Finding("P04", ERROR, cd.name, f"В реестре {n} интервью",
                           "Для проверки проблемы нужно 8–10 интервью с сегментом, включая тех, кто платит."))
    elif n < 8:
        out.append(Finding("P04", WARN, cd.name, f"В реестре {n} интервью", "Доведите до 8–10 с платящим сегментом."))
    channels = {r.get("Канал поиска", "").strip().lower() for r in reg if not md.is_empty(r.get("Канал поиска", ""))}
    if n and len(channels) < 2:
        out.append(Finding("P04", WARN, cd.name, "Все интервью из одного канала",
                           "Добавьте второй канал: профильные чаты, выставки, холодные письма, LinkedIn/HH."))
    for r in reg:
        miss = [c for c in ("Дата", "Кто проводил", "Запись") if md.is_empty(r.get(c, ""))]
        if miss:
            out.append(Finding("P04", ERROR, cd.name, f"Интервью {r.get('ID', '?')}: не заполнено {', '.join(miss)}",
                               "Реестр: дата, кто проводил, ссылка на запись или расшифровку."))
    dep = [r for r in reg if r.get("Связь с автором", "").strip().lower() not in ("", "нет")
           and not md.is_empty(r.get("Связь с автором", ""))]
    if n and len(dep) / n > 0.3:
        out.append(Finding("P15", WARN, cd.name, f"{len(dep)} из {n} респондентов связаны с автором",
                           "Коллеги, родственники и сотрудники своей компании не подтверждают рынок. Добавьте независимых респондентов."))
    ans = [r for t in md.tables(cd.body()) for r in t if "Вопрос" in r]
    cells = [v for r in ans for k, v in r.items() if k != "Вопрос"]
    if cells and sum(1 for c in cells if md.is_empty(c)) / len(cells) > 0.5:
        out.append(Finding("P04", ERROR, cd.name, "Таблица ответов заполнена меньше чем наполовину",
                           "Заполните «вопросы × респонденты» короткими ответами или цитатами."))
    return out


# ---------------------------------------------------------------- P05, P13

def check_baseline_and_competitors(pr, today):
    out = []
    vc = pr.get("03")
    if vc:
        names = " ".join(r.get("Альтернатива", "") + " " + r.get("Класс решения", "")
                         for t in md.tables(vc.body()) for r in t).lower()
        for need, rx in (("ручной процесс", r"руч"), ("Excel или таблицы", r"excel|таблиц"),
                         ("«просто ChatGPT / LLM-агент»", r"chatgpt|llm|gpt|gigachat|алис|yandexgpt")):
            if not re.search(rx, names):
                out.append(Finding("P05", ERROR, vc.name, f"В конкурентах нет альтернативы: {need}",
                                   "Это главный конкурент почти любого ИИ-продукта — разберите его."))
        rows = [r for t in md.tables(vc.body()) for r in t if "Альтернатива" in r]
        empty = [r["Альтернатива"] for r in rows if md.is_empty(r.get("Как закрывает задачу", ""))]
        if empty:
            out.append(Finding("P13", WARN, vc.name, f"Не разобраны альтернативы: {', '.join(empty)[:120]}",
                               "Опишите, как каждая альтернатива закрывает задачу клиента и чем вы лучше и хуже."))
    return out


# ---------------------------------------------------------------- P06

def check_payer(pr, today):
    pas = pr.get("00")
    if not pas:
        return []
    v = md.fields(pas.body()).get("платящий клиент (кто принимает решение и платит)", "")
    if md.is_empty(v):
        return [Finding("P06", ERROR, pas.name, "Не определён платящий клиент",
                        "Назовите, кто принимает решение и из какого бюджета платит. Без него нельзя проверить УЦП.")]
    return []


# ---------------------------------------------------------------- P07, P10, P17

HYP_FIELDS = ["если", "то метрика", "бейзлайн", "порог", "выборка и данные", "срок проверки",
              "опровергнута, если", "если подтвердится", "если не подтвердится", "порог зафиксирован", "статус"]


def _hypotheses(doc):
    return [s for s in doc.sections if HYP_ID_RE.match(s.title)]


def check_hypotheses(pr, today):
    out = []
    for num in ("04", "07"):
        d = pr.get(num)
        if not d:
            continue
        hs = _hypotheses(d)
        if not hs:
            out.append(Finding("P10", ERROR, d.name, "Не найдено ни одной гипотезы (раздел «## H1: …» или «## ЛГ1: …»)",
                               "Оформите гипотезу по шаблону."))
        for s in hs:
            hid = s.title.split(":")[0]
            f = md.fields(s.text)
            miss = [k for k in HYP_FIELDS if md.is_empty(f.get(k, ""))
                    or (k == "статус" and "|" in f.get(k, ""))]  # оставлен список вариантов из шаблона
            if miss:
                out.append(Finding("P10", ERROR, d.name, f"{hid}: не заполнено — {', '.join(miss)}",
                                   "Гипотеза без бейзлайна, условия опровержения и правила решения — это план или требование."))
            whole = " ".join(f.get(k, "") for k in ("если", "то метрика", "порог"))
            if REQ_RE.search(whole) and md.is_empty(f.get("бейзлайн", "")):
                out.append(Finding("P10", ERROR, d.name, f"{hid}: похоже на требование к продукту, а не на гипотезу",
                                   "Добавьте, с чем сравниваете (бейзлайн) и что будет, если результат не получится."))
            fixed = md.dates(f.get("порог зафиксирован", ""))
            measured = md.dates(f.get("результат", ""))
            status = f.get("статус", "").lower().strip()
            if fixed and measured and min(fixed) > min(measured):
                out.append(Finding("P07", ERROR, d.name, f"{hid}: порог зафиксирован ({min(fixed)}) после замера ({min(measured)})",
                                   "Порог, выбранный после замера, — подгонка. Зафиксируйте новый порог и повторите замер."))
            if status in ("подтверждена", "опровергнута"):
                if md.is_empty(f.get("результат", "")):
                    out.append(Finding("P17", ERROR, d.name, f"{hid}: статус «{status}», но результата нет",
                                       "Укажите число, дату замера и ссылку на сырые данные."))
                if not fixed:
                    out.append(Finding("P07", ERROR, d.name, f"{hid}: не указано, когда зафиксирован порог",
                                       "Дата и ссылка на коммит или документ, где порог записан до замера."))
                end = md.dates(f.get("срок проверки", ""))
                if status == "подтверждена" and end and max(end) > today.isoformat():
                    out.append(Finding("P17", WARN, d.name, f"{hid}: «подтверждена» до окончания срока проверки ({max(end)})",
                                       "Называйте это предварительным результатом, пока срок не истёк."))
            if not md.is_empty(f.get("выборка и данные", "")) and SYNTH_RE.search(f.get("выборка и данные", "")):
                out.append(Finding("P14", WARN, d.name, f"{hid}: проверка на синтетических данных или заглушке",
                                   "Синтетика годится для отладки, но не как доказательство. Нужны реальные данные."))
    return out


# ---------------------------------------------------------------- P09

def check_personal_link(pr, today):
    d = pr.get("07")
    if not d:
        return []
    out = []
    for s in _hypotheses(d):
        hid = s.title.split(":")[0]
        f = md.fields(s.text)
        link = f.get("связь с гипотезой проекта", "")
        if md.is_empty(link) or not re.search(r"\bH\d+\b", link):
            out.append(Finding("P09", ERROR, d.name, f"{hid}: не указано, частью какой гипотезы проекта она является",
                               "Укажите H1, H2… из 04_product_hypothesis.md."))
        eff = f.get("как влияет на метрику проекта", "")
        if md.is_empty(eff):
            out.append(Finding("P09", ERROR, d.name, f"{hid}: не показано влияние на метрику проекта",
                               "Посчитайте: «−20% времени ответа даёт +X к конверсии, потому что…»."))
        elif not re.search(r"\d", eff):
            out.append(Finding("P09", WARN, d.name, f"{hid}: влияние на метрику описано без чисел",
                               "Не «связана», а сколько даёт и почему."))
    return out


# ---------------------------------------------------------------- P08

def check_architecture(pr, today):
    role = pr.get("06")
    prog = md.fields(role.body()).get("программа", "") if role else ""
    dip = "ДИП" in prog and "|" not in prog
    arc = pr.get("11")
    level = ERROR if dip else WARN
    if not arc:
        return [Finding("P08", level, "11_architecture.md", "Нет файла архитектуры", "Скопируйте шаблон 11_architecture.md.")] if dip else []
    out = []
    body = arc.body()
    if "```mermaid" not in body and not re.search(r"\.(png|svg|jpg|drawio)\b", body):
        out.append(Finding("P08", level, arc.name, "Нет схемы архитектуры", "Добавьте mermaid-схему или ссылку на изображение."))
    integ = [r for t in md.tables(body) for r in t if "Система" in r and not md.is_empty(r.get("Система", ""))]
    if not integ:
        out.append(Finding("P08", level, arc.name, "Не описаны внешние интеграции",
                           "Оплата, ЭДО, CRM, учётные системы клиента — что реализовано и что в плане."))
    return out


# ---------------------------------------------------------------- P14

def check_synthetic(pr, today):
    out = []
    for num in ("09", "10"):
        d = pr.get(num)
        if d and SYNTH_RE.search(d.body()):
            out.append(Finding("P14", WARN, d.name, "Упоминаются синтетические данные или заглушки",
                               "Покажите и результат на реальных данных; сравните с бейзлайном «без ИИ» и «просто LLM»."))
    return out


# ---------------------------------------------------------------- P12

def check_problem_sources(pr, today):
    pb, cd = pr.get("01"), pr.get("02")
    if not pb:
        return []
    src = md.fields(pb.body()).get("источник цифры", "")
    ids = set(INTERVIEW_ID_RE.findall(src))
    known = set(INTERVIEW_ID_RE.findall(cd.body())) if cd else set()
    if md.is_empty(src):
        return [Finding("P12", ERROR, pb.name, "У цифры боли не указан источник",
                        "Сошлитесь на интервью из реестра (И1, И2…) или на собственный замер.")]
    if not ids and not LINK_RE.search(src):
        return [Finding("P12", WARN, pb.name, "Цифра боли не ссылается на интервью из реестра",
                        "Литература и личный опыт — только дополнение. Подтвердите своими интервью.")]
    unknown = ids - known
    if unknown:
        return [Finding("P12", ERROR, pb.name, f"Ссылка на интервью, которых нет в реестре: {', '.join(sorted(unknown))}",
                        "Добавьте их в реестр 02_custdev.md или исправьте ссылку.")]
    return []


# ---------------------------------------------------------------- P21

def check_theory(pr, today):
    d = pr.get("08")
    if not d:
        return []
    rows = [r for t in md.tables(d.body()) for r in t if "Источник" in r and not md.is_empty(r.get("Источник", ""))]
    out = []
    if len(rows) < 5:
        out.append(Finding("P21", WARN, d.name, f"Источников: {len(rows)}",
                           "Добавьте исследования и отраслевые отчёты, а не только документацию."))
    if rows and all("документац" in r.get("Тип (исследование, отраслевой отчёт, документация, аналог)", "").lower() for r in rows):
        out.append(Finding("P21", WARN, d.name, "Все источники — документация",
                           "Нужны исследования и данные, из которых следуют гипотеза, бейзлайн и порог."))
    return out


# ---------------------------------------------------------------- P22

def check_slides(pr, today):
    out = []
    for d in pr.docs.values():
        sec = d.section("На слайд")
        if not sec:
            continue
        b = [x for x in md.bullets(sec[0].text) if not md.is_empty(x)]
        if len(b) > 6:
            out.append(Finding("P22", WARN, d.name, f"На слайде {len(b)} пунктов", "Оставьте не больше 6 — остальное в заметки докладчика."))
    return out


# ---------------------------------------------------------------- P19

def _git_date(path):
    """Дата последнего коммита файла: после clone или копирования дата на диске не показательна."""
    import subprocess
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%cI", "--", path.name], cwd=path.parent,
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    s = r.stdout.strip()
    return dt.datetime.fromisoformat(s).replace(tzinfo=None) if r.returncode == 0 and s else None


def check_deadline(pr, deadline):
    if not deadline:
        pas = pr.get("00")
        ds = md.dates(md.fields(pas.body()).get("срок сдачи материалов", "")) if pas else []
        deadline = ds[0] if ds else None
    if not deadline:
        return []
    limit = dt.datetime.fromisoformat(deadline) + dt.timedelta(days=1)
    late = []
    for p in pr.root.rglob("*"):
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(pr.root).parts):
            m = _git_date(p) or dt.datetime.fromtimestamp(p.stat().st_mtime)
            if m > limit:
                late.append((p.relative_to(pr.root), m.date()))
    if late:
        names = ", ".join(f"{n} ({d})" for n, d in sorted(late)[:8])
        return [Finding("P19", INFO, ".", f"Изменено после срока {deadline}: {len(late)} файлов — {names}",
                        "Комиссия видит даты изменения. Изменения после срока покажите отдельно.")]
    return []


# ---------------------------------------------------------------- отчёт

def summary(findings):
    by = {}
    for crit, codes in CRITERIA.items():
        fs = [f for f in findings if f.code in codes]
        by[crit] = (sum(f.level == ERROR for f in fs), sum(f.level == WARN for f in fs))
    return by


def to_markdown(findings, root, today=None):
    lines = [f"# Отчёт самопроверки: {Path(root).name}", "",
             f"Дата: {(today or dt.date.today()).isoformat()}. Проверки без ИИ; описание проблем — docs/problems.md.", "",
             "| Критерий | Ошибки | Внимание |", "|---|---|---|"]
    for crit, (e, w) in summary(findings).items():
        lines.append(f"| {crit} | {e} | {w} |")
    lines.append("")
    for level in (ERROR, WARN, INFO):
        fs = [f for f in findings if f.level == level]
        if not fs:
            continue
        lines += [f"## {level.capitalize()} ({len(fs)})", ""]
        for f in fs:
            lines.append(f"- **{f.code}** `{f.file}` — {f.message}. {f.fix}")
        lines.append("")
    return "\n".join(lines)
