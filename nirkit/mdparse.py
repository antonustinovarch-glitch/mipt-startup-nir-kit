"""Минимальный разбор markdown-шаблонов: разделы, поля «- Ключ: значение», таблицы."""
import re
from dataclasses import dataclass, field
from pathlib import Path

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
HINT_RE = re.compile(r"<[^<>\n]{1,200}>")
DATE_RE = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")


@dataclass
class Section:
    title: str
    level: int
    lines: list = field(default_factory=list)

    @property
    def text(self):
        return "\n".join(self.lines)


@dataclass
class Doc:
    path: Path
    raw: str
    sections: list

    @property
    def name(self):
        return self.path.name

    def section(self, prefix):
        prefix = prefix.lower()
        return [s for s in self.sections if s.title.lower().startswith(prefix)]

    def body(self):
        return strip_comments(self.raw)


def strip_comments(text):
    return COMMENT_RE.sub("", text)


def is_empty(value):
    """Пусто, если значение не заполнено или осталась подсказка шаблона."""
    v = HINT_RE.sub("", value or "").strip(" .,;:-—|")
    return not v or v in {"...", "…", "ГГГГ-ММ-ДД"}


def has_hint(value):
    return bool(HINT_RE.search(value or ""))


def load(path):
    path = Path(path)
    raw = path.read_text(encoding="utf-8")
    sections = [Section("", 0)]
    in_code = False
    for line in strip_comments(raw).splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
        m = None if in_code else re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            sections.append(Section(m.group(2).strip(), len(m.group(1))))
        else:
            sections[-1].lines.append(line)
    return Doc(path, raw, sections)


def fields(text):
    """«- Ключ: значение» → {ключ (нижний регистр): значение}."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*[-*]\s+([^:]{1,80}):\s*(.*)$", line)
        if m:
            out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def tables(text):
    """Все таблицы раздела: список списков словарей {заголовок: ячейка}."""
    result, cur = [], []
    for line in text.splitlines() + [""]:
        if line.strip().startswith("|"):
            cur.append(line.strip())
            continue
        if len(cur) >= 2:
            head = _cells(cur[0])
            rows = []
            for r in cur[2:]:
                cells = _cells(r)
                cells += [""] * (len(head) - len(cells))
                rows.append(dict(zip(head, cells)))
            result.append(rows)
        cur = []
    return result


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def dates(text):
    return [f"{y}-{m}-{d}" for y, m, d in DATE_RE.findall(text or "")]


def bullets(text):
    return [re.sub(r"^\s*[-*]\s+", "", l).strip() for l in text.splitlines() if re.match(r"^\s*[-*]\s+", l)]
