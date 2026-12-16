"""Загрузка промптов из prompts/ и сборка запроса с материалами проекта."""
import re
import sys
import os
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


DEFAULT_MAX_CHARS = 200000  # ≈50 тыс. токенов: помещается в контекст Алисы (65 тыс.)


def materials(project, files, max_chars=None):
    if max_chars is None:
        max_chars = int(os.environ.get("NIRKIT_MAX_CHARS") or DEFAULT_MAX_CHARS)
    project = Path(project)
    parts = []
    names = files if files and files != ["*"] else [
        p.name for p in sorted(project.glob("*.md")) if re.match(r"\d\d_", p.name)]  # без deck_*.md и README.md
    for name in names:
        hits = sorted(project.glob(name))
        for p in hits:
            parts.append((p.name, f"===== ФАЙЛ: {p.name} =====\n{redact(p.read_text(encoding='utf-8'))}"))
        if not hits:
            parts.append((name, f"===== ФАЙЛ: {name} =====\n[файл отсутствует]"))
    text = "\n\n".join(t for _, t in parts)
    if len(text) > max_chars:
        kept, size = [], 0
        for name, t in parts:
            size += len(t) + 2
            if size > max_chars:
                break
            kept.append(name)
        dropped = [n for n, _ in parts if n not in kept]
        cut = next((n for n in dropped), None)
        print(f"внимание: материалы ({len(text)} симв.) длиннее лимита {max_chars}; "
              f"обрезан {cut}, не попали: {', '.join(dropped[1:]) or '—'}. "
              "Сократите файлы или увеличьте лимит: --max-chars / NIRKIT_MAX_CHARS", file=sys.stderr)
        text = text[:max_chars] + f"\n\n[материалы обрезаны по длине: не попали {', '.join(dropped)}]"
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
