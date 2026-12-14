"""Поиск секретов в материалах. Значения никогда не печатаются и не отправляются в LLM."""
import re
from pathlib import Path

RISKY_NAMES = {"kaggle.json", ".env", "credentials.json", "id_rsa", "id_ed25519", "service_account.json",
               "client_secret.json", "token.json", "authorized_key.json"}
TEXT_EXT = {".md", ".txt", ".py", ".ipynb", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".env",
            ".js", ".ts", ".sh", ".csv", ".html", ".xml", ".sql"}
PATTERNS = [
    ("приватный ключ", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("токен GitHub", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("ключ OpenAI-подобного API", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("ключ Google API", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("ключ AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("ключ Yandex Cloud", re.compile(r"\bAQVN[A-Za-z0-9_-]{30,}\b")),
    ("IAM-токен Yandex Cloud", re.compile(r"\bt1\.[A-Za-z0-9_-]{40,}")),
    ("токен Telegram-бота", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b")),
    ("Basic-ключ авторизации", re.compile(r"Basic\s+[A-Za-z0-9+/]{40,}={0,2}")),
    ("присвоение секрета", re.compile(
        r"(?i)\b(api[_-]?key|secret|token|password|passwd|пароль|логин и пароль|authorization[_-]?key)\b"
        r"\s*[:=]\s*['\"]?[^\s'\"<>]{6,}")),
]


def scan_secrets(root, max_bytes=1_000_000):
    """Возвращает [(файл, строка, тип)] без самих значений."""
    root = Path(root)
    hits = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or ".git" in p.parts:
            continue
        rel = str(p.relative_to(root))
        if p.name.lower() in RISKY_NAMES:
            hits.append((rel, 0, f"файл {p.name}"))
            continue
        if p.suffix.lower() not in TEXT_EXT or p.stat().st_size > max_bytes:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if "<" in line and ">" in line and "nirkit" in line:
                continue
            for kind, rx in PATTERNS:
                if rx.search(line):
                    hits.append((rel, i, kind))
                    break
    return hits
