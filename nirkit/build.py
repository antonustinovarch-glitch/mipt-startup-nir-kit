"""Сборка презентации из md-файлов проекта: deck.md (pandoc) и, если установлен pandoc, .pptx."""
import re
import shutil
import subprocess
from pathlib import Path

from . import mdparse as md

DECKS = {
    "team": ["00", "01", "02", "03", "04", "05", "12"],
    "personal": ["06", "07", "08", "09", "10", "11", "13"],
}
WITH_TABLE = {"10": "Гипотеза", "13": "Инструмент"}  # в 13_ai_usage.md нет раздела «На слайд» — выводим таблицу


def _slide(doc, num):
    title = next((s.title for s in doc.sections if s.level == 1), doc.name)
    sec = doc.section("На слайд")
    bullets = [b for b in md.bullets(sec[0].text) if not md.is_empty(b)] if sec else []
    lines = [f"# {title}", ""]
    if bullets or sec or num not in WITH_TABLE:
        lines += [f"- {b}" for b in bullets] or ["- [раздел «На слайд» не заполнен]"]
    if num in WITH_TABLE:
        block = re.search(r"((?:^\|.*\|\s*$\n?)+)", doc.body(), re.M)
        if block:
            lines += ["", block.group(1).strip()]
    if num == "11":
        img = re.search(r"\(([^)]+\.(?:png|jpg|svg))\)", doc.body())
        if img:
            lines += ["", f"![Архитектура]({img.group(1)})"]
        elif "```mermaid" in doc.body():
            lines += ["", "- Схема: см. 11_architecture.md (экспортируйте mermaid в PNG и дайте ссылку на файл)"]
    return "\n".join(lines)


def build(project, deck="team", out=None, reference_doc=None):
    project = Path(project)
    docs = {p.name[:2]: md.load(p) for p in sorted(project.glob("*.md")) if re.match(r"\d\d_", p.name)}
    pas = docs.get("00")
    f = md.fields(pas.body()) if pas else {}
    name = f.get("название проекта", project.name)
    sub = f.get("одной фразой", "")
    if deck == "personal" and "06" in docs:
        who = md.fields(docs["06"].body())
        sub = f"{who.get('фио', '')}, {who.get('программа', '')}: {who.get('роль в команде', '')}"
    q = lambda v: v.replace("\\", "\\\\").replace('"', '\\"')  # кавычки в названии ломают YAML
    parts = [f"---\ntitle: \"{q(name)}\"\nsubtitle: \"{q(sub)}\"\nlang: ru\n---"]
    missing = []
    for num in DECKS[deck]:
        if num in docs:
            parts.append(_slide(docs[num], num))
        else:
            missing.append(num)
    out = Path(out or project / f"deck_{deck}")
    out.parent.mkdir(parents=True, exist_ok=True)
    deck_md = out.with_suffix(".md")
    deck_md.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    result = {"md": deck_md, "pptx": None, "missing": missing}
    if shutil.which("pandoc"):
        cmd = ["pandoc", str(deck_md), "-o", str(out.with_suffix(".pptx")), "--resource-path", str(project)]
        if reference_doc:
            cmd += ["--reference-doc", str(reference_doc)]
        subprocess.run(cmd, check=True)
        result["pptx"] = out.with_suffix(".pptx")
    return result
