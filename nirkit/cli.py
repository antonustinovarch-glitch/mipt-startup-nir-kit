"""Командная строка: python -m nirkit <команда>."""
import argparse
import datetime as dt
import json
import re
import shutil
import sys
from pathlib import Path

from . import __version__, build as builder, checks, evidence, llm, mdparse, prompts

ROOT = Path(__file__).resolve().parent.parent


def cmd_init(a):
    dst = Path(a.dir)
    dst.mkdir(parents=True, exist_ok=True)
    copied = []
    for p in sorted((ROOT / "templates" / "project").glob("*.md")):
        if a.personal and p.name[:2] in ("00", "01", "02", "03", "04", "05", "12"):
            continue
        t = dst / p.name
        if t.exists() and not a.force:
            continue
        shutil.copy(p, t)
        copied.append(p.name)
    print(f"Шаблоны скопированы в {dst}: {len(copied)} файлов")
    print("Дальше: заполните файлы и запустите  python -m nirkit check", dst)
    return 0


def cmd_check(a):
    today = dt.date.fromisoformat(a.today) if a.today else None
    fs = checks.run_all(a.dir, today=today, deadline=a.deadline)
    report = checks.to_markdown(fs, a.dir, today=today)
    if a.report:
        Path(a.report).write_text(report, encoding="utf-8")
        print(f"Отчёт: {a.report}")
    print(report)
    return 1 if any(f.level == checks.ERROR for f in fs) and a.strict else 0


def cmd_list(a):
    ps = prompts.all_prompts()
    for kind, title in (("qg", "Проверки (quality gate)"), ("assist", "Помощники")):
        print(f"\n{title}:")
        for pid, p in ps.items():
            if p["kind"] == kind:
                probs = ",".join(p.get("problem") or [])
                print(f"  {pid:28} {probs:14} {p.get('title', '')}")
    return 0


def _pick(pid):
    ps = prompts.all_prompts()
    if pid not in ps:
        sys.exit(f"Нет промпта {pid}. Список: python -m nirkit list")
    return ps[pid]


def _read_input(a, prompt=None):
    if prompt is not None and "{{ВВОД}}" not in prompt["body"]:
        return ""  # промпту не нужен ввод — не ждём stdin (иначе зависает в CI и в конвейерах)
    if getattr(a, "input", None):
        p = Path(a.input)
        return p.read_text(encoding="utf-8") if p.exists() else a.input
    if not sys.stdin.isatty():
        return sys.stdin.read()
    return ""


def _apply_max_chars(a):
    if getattr(a, "max_chars", None):
        import os
        os.environ["NIRKIT_MAX_CHARS"] = str(a.max_chars)


def cmd_prompt(a):
    _apply_max_chars(a)
    p = _pick(a.id)
    msgs = prompts.build_messages(p, project=a.dir, user_input=_read_input(a, p), extra_files=a.extra or ())
    text = prompts.as_paste(msgs)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"Промпт сохранён: {a.out} ({len(text)} символов). Вставьте его в чат модели.")
    else:
        print(text)
    return 0


def _run(p, a, project=None, user_input=None):
    _apply_max_chars(a)
    msgs = prompts.build_messages(p, project=project, user_input=user_input, extra_files=a.extra or ())
    return llm.chat(msgs, provider=a.provider, model=a.model)


def cmd_review(a):
    llm.load_dotenv()
    ps = prompts.all_prompts()
    ids = a.only.split(",") if a.only else [k for k, v in ps.items() if v["kind"] == "qg"]
    out = Path(a.out or Path(a.dir) / "review")
    out.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    summary = [f"# Разбор ИИ: {Path(a.dir).name}", "", f"{stamp}, провайдер {a.provider}, модель {a.model or 'по умолчанию'}.",
               "Ответы модели — подсказка для самопроверки, а не оценка комиссии. Перепроверяйте каждое утверждение.", ""]
    stats = []
    for pid in ids:
        p = ps.get(pid)
        if not p:
            print(f"пропущен неизвестный промпт {pid}")
            continue
        print(f"→ {pid} …", flush=True)
        try:
            text = _run(p, a, project=a.dir)
        except llm.LLMError as e:
            print(f"   ошибка: {e}")
            summary.append(f"- {pid}: ошибка — {e}")
            stats.append({"prompt": pid, **llm.LAST_STATS, "error": str(e)[:300]})
            continue
        stats.append({"prompt": pid, **llm.LAST_STATS, "output_chars": len(text),
                      "has_verdict": bool(re.search(r"(?im)^\**\s*итог", text))})
        print(f"   {llm.LAST_STATS.get('total_tokens')} токенов, {llm.LAST_STATS.get('seconds')} с", flush=True)
        (out / f"{pid}.md").write_text(f"# {p.get('title', pid)}\n\n{text}\n", encoding="utf-8")
        verdict = re.search(r"(?im)^\**\s*итог\s*\**\s*[:—-]\s*(.+)$", text)
        summary.append(f"- [{p.get('title', pid)}]({pid}.md) — {verdict.group(1).strip() if verdict else 'см. файл'}")
    tot = lambda k: sum(r.get(k) or 0 for r in stats)
    summary += ["", "## Статистика", "",
                f"Проверок: {len(stats)}, ошибок: {sum('error' in r for r in stats)}, "
                f"токенов: {tot('prompt_tokens')} на входе + {tot('completion_tokens')} на выходе = {tot('total_tokens')}, "
                f"время: {round(tot('seconds'), 1)} с. Подробно — stats.json."]
    (out / "stats.json").write_text(json.dumps({"date": stamp, "project": Path(a.dir).name, "provider": a.provider,
                                                "model": a.model, "runs": stats}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    (out / "README.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(f"Готово: {out / 'README.md'}; токенов всего {tot('total_tokens')}")
    return 0


def cmd_assist(a):
    llm.load_dotenv()
    p = _pick(a.id)
    text = _run(p, a, project=a.dir, user_input=_read_input(a, p))
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(f"Сохранено: {a.out}")
    else:
        print(text)
    return 0


def cmd_build(a):
    res = builder.build(a.dir, deck=a.deck, out=a.out, reference_doc=a.reference_doc)
    print(f"Слайды (markdown): {res['md']}")
    if res["pptx"]:
        print(f"Презентация: {res['pptx']}")
    else:
        print("pandoc не найден — установите его (https://pandoc.org), чтобы получить .pptx")
    if res["missing"]:
        print("Нет файлов:", ", ".join(res["missing"]))
    return 0


def _shingles(text, n=5):
    words = re.findall(r"\w+", text.lower())
    return {" ".join(words[i:i + n]) for i in range(max(len(words) - n + 1, 0))}


def cmd_similar(a):
    def load(path):
        p = Path(path)
        files = sorted(p.glob("*.md")) if p.is_dir() else [p]
        return "\n".join(f.read_text(encoding="utf-8", errors="ignore") for f in files)
    x, y = _shingles(load(a.a)), _shingles(load(a.b))
    if not x or not y:
        print("Мало текста для сравнения")
        return 0
    share = len(x & y) / min(len(x), len(y))
    print(f"Совпадающих фрагментов по 5 слов: {share:.0%}")
    if share > 0.3:
        print("Внимание (P15): личные материалы сильно совпадают. Личная презентация должна быть своей.")
    return 0


def cmd_evidence(a):
    authors = None
    if a.role:
        f = mdparse.fields(mdparse.load(a.role).body())
        raw = f.get("аккаунты git, под которыми я коммичу", "") + "," + f.get("другие авторы в репозитории и их роль", "")
        # «student-b — документы CustDev» → «student-b»: роль после тире и пояснение в скобках отбрасываем
        names = (re.split(r"\s+[—–-]\s+|\s*\(", x)[0].strip() for x in re.split(r"[,;]", raw))
        authors = {x for x in names if x and not mdparse.is_empty(x)}
    host = project = None
    if a.github:
        host, project = "github", a.github
    elif a.gitlab:
        host, project = "gitlab", a.gitlab
    if a.offline:
        host, project = "none", None
    if a.deadline:
        try:
            dt.date.fromisoformat(a.deadline)
        except ValueError:
            print(f"Ошибка: срок {a.deadline!r} — нужен формат ГГГГ-ММ-ДД", file=sys.stderr)
            return 2
    try:
        data = evidence.build_pack(a.repo, a.out, deadline=a.deadline, host=host, project=project,
                                   gitlab_host=a.gitlab_host, no_paths=a.no_paths, no_messages=a.no_messages,
                                   bundle=a.bundle, authors=authors, version=__version__)
    except RuntimeError as e:
        print(f"Ошибка: {a.repo} — не удалось прочитать git-репозиторий ({e})", file=sys.stderr)
        return 2
    an = data["analysis"]
    srv = data["server"]
    print(f"Пакет собран: {a.out}")
    print(f"Коммитов: {len(data['git']['commits'])}, авторов: {len(an['authors'])}, "
          f"данные сервера: {'да (' + srv['host'] + ')' if srv else 'нет'}")
    if srv and srv["errors"]:
        print("Не удалось получить с сервера:", "; ".join(srv["errors"]))
    print("Красные флаги:" if an["flags"] else "Красных флагов нет.")
    for f in an["flags"]:
        print(" -", f)
    print("Перед отправкой откройте evidence.md и убедитесь, что в нём нет того, что нельзя показывать.")
    return 0


def cmd_providers(a):
    llm.load_dotenv()
    for name, cfg in llm.PROVIDERS.items():
        mark = "настроен" if llm.configured(name) else "не настроен"
        print(f"{name:9} {mark:12} модель по умолчанию: {cfg['model'] or 'NIRKIT_MODEL'}  ({cfg['doc']})")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nirkit", description="Самопроверка материалов НИР и сборка презентации")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="скопировать шаблоны в папку проекта")
    s.add_argument("dir")
    s.add_argument("--personal", action="store_true", help="только личные файлы (06–11, 13)")
    s.add_argument("--force", action="store_true", help="перезаписать существующие")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("check", help="проверки без ИИ")
    s.add_argument("dir")
    s.add_argument("--deadline", help="срок сдачи, ГГГГ-ММ-ДД (иначе из 00_passport.md)")
    s.add_argument("--today", help=argparse.SUPPRESS)
    s.add_argument("--report", help="сохранить отчёт в файл")
    s.add_argument("--strict", action="store_true", help="код выхода 1 при ошибках (для CI)")
    s.set_defaults(fn=cmd_check)

    sub.add_parser("list", help="список промптов").set_defaults(fn=cmd_list)
    sub.add_parser("providers", help="какие LLM настроены").set_defaults(fn=cmd_providers)

    def llm_args(s):
        s.add_argument("--provider", default="yandex", choices=list(llm.PROVIDERS))
        s.add_argument("--model")
        s.add_argument("--extra", nargs="*", help="дополнительные файлы: расшифровки, текст питча")
        s.add_argument("--max-chars", type=int, help="лимит материалов в символах (по умолчанию 200000)")

    s = sub.add_parser("prompt", help="собрать промпт для вставки в чат (без API)")
    s.add_argument("id")
    s.add_argument("dir", nargs="?")
    s.add_argument("--input", help="текст или файл для помощника")
    s.add_argument("--extra", nargs="*")
    s.add_argument("--out")
    s.add_argument("--max-chars", type=int, help="лимит материалов в символах (по умолчанию 200000)")
    s.set_defaults(fn=cmd_prompt)

    s = sub.add_parser("review", help="прогнать проверки-промпты через LLM")
    s.add_argument("dir")
    s.add_argument("--only", help="через запятую: qg-hypothesis,qg-economics")
    s.add_argument("--out")
    llm_args(s)
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("assist", help="помощник: сформулировать гипотезу, гайд интервью и др.")
    s.add_argument("id")
    s.add_argument("dir", nargs="?")
    s.add_argument("--input")
    s.add_argument("--out")
    llm_args(s)
    s.set_defaults(fn=cmd_assist)

    s = sub.add_parser("build", help="собрать презентацию из md")
    s.add_argument("dir")
    s.add_argument("--deck", choices=list(builder.DECKS), default="team")
    s.add_argument("--out")
    s.add_argument("--reference-doc", help="pptx-шаблон оформления")
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("evidence", help="пакет доказательств по репозиторию без раскрытия кода")
    s.add_argument("repo", help="путь к локальному git-репозиторию")
    s.add_argument("--out", default="evidence", help="папка пакета (по умолчанию ./evidence)")
    s.add_argument("--deadline", help="срок сдачи, ГГГГ-ММ-ДД")
    s.add_argument("--github", help="owner/repo — данные сервера GitHub (токен в GITHUB_TOKEN)")
    s.add_argument("--gitlab", help="group/project — данные сервера GitLab (токен в GITLAB_TOKEN)")
    s.add_argument("--gitlab-host", help="адрес своего GitLab, по умолчанию https://gitlab.com")
    s.add_argument("--offline", action="store_true", help="не обращаться к серверу")
    s.add_argument("--no-paths", action="store_true", help="скрыть пути файлов (только папка/*.расширение)")
    s.add_argument("--no-messages", action="store_true", help="скрыть сообщения коммитов и названия PR/MR")
    s.add_argument("--bundle", action="store_true", help="добавить repo.bundle — полный архив git (с кодом!)")
    s.add_argument("--role", help="06_role.md — сверить авторов коммитов с заявленными аккаунтами")
    s.set_defaults(fn=cmd_evidence)

    s = sub.add_parser("similar", help="совпадение текстов двух файлов или папок (P15)")
    s.add_argument("a")
    s.add_argument("b")
    s.set_defaults(fn=cmd_similar)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except llm.LLMError as e:
        print(f"Ошибка LLM: {e}", file=sys.stderr)
        return 2
