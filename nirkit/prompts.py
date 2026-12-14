"""Загрузка промптов из prompts/ и сборка запроса с материалами проекта."""
import re
from pathlib import Path

from .secrets import PATTERNS

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"

SYSTEM = (ROOT / "prompts" / "_system.md")


def _frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            v = [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
        meta[k.strip()] = v
    return meta, m.group(2).strip()


def all_prompts():
    out = {}
    for p in sorted(PROMPTS.glob("*/*.md")):
        meta, body = _frontmatter(p.read_text(encoding="utf-8"))
        meta.setdefault("id", p.stem)
        meta["kind"] = p.parent.name
        meta["path"] = p
        meta["body"] = body
        out[meta["id"]] = meta
    return out


def redact(text):
    """Строки, похожие на секреты, не уходят в LLM."""
    lines = []
    for line in text.splitlines():
        if any(rx.search(line) for _, rx in PATTERNS):
            lines.append("[строка удалена: похоже на секрет]")
        else:
            lines.append(line)
    return "\n".join(lines)


def materials(project, files, max_chars=60000):
    project = Path(project)
    parts = []
    names = files if files and files != ["*"] else [
        p.name for p in sorted(project.glob("*.md")) if re.match(r"\d\d_", p.name)]  # без deck_*.md и README.md
    for name in names:
        hits = sorted(project.glob(name))
        for p in hits:
            parts.append(f"===== ФАЙЛ: {p.name} =====\n{redact(p.read_text(encoding='utf-8'))}")
        if not hits:
            parts.append(f"===== ФАЙЛ: {name} =====\n[файл отсутствует]")
    text = "\n\n".join(parts)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n\n[материалы обрезаны по длине]"
    return text


def build_messages(prompt, project=None, user_input=None, extra_files=()):
    system = SYSTEM.read_text(encoding="utf-8").strip()
    body = prompt["body"]
    mats = ""
    files = prompt.get("files", ["*"])
    if project and files:
        mats = materials(project, list(files))
    for f in extra_files:
        p = Path(f)
        mats += f"\n\n===== ДОПОЛНИТЕЛЬНО: {p.name} =====\n{redact(p.read_text(encoding='utf-8', errors='ignore'))}"
    body = body.replace("{{МАТЕРИАЛЫ}}", mats.strip() or "[материалы не переданы]")
    body = body.replace("{{ВВОД}}", (user_input or "").strip() or "[пусто]")
    return [{"role": "system", "content": system}, {"role": "user", "content": body}]


def as_paste(messages):
    """Один текст для вставки в веб-чат (GigaChat, Алиса, DeepSeek и т. п.)."""
    return messages[0]["content"] + "\n\n---\n\n" + messages[1]["content"]
