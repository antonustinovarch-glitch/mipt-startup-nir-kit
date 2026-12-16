"""Пакет доказательств по репозиторию без раскрытия кода.

Студент запускает у себя:  python -m nirkit evidence <путь к репозиторию> --deadline 2026-11-15
и отдаёт комиссии папку evidence/. В ней:
  evidence.json  — метаданные коммитов, веток, тегов (без кода), события сервера GitHub/GitLab
  evidence.md    — отчёт для человека: хронология, вклад авторов, красные флаги
  MANIFEST.sha256 — контрольные суммы файлов пакета
  repo.bundle    — (по флагу --bundle) полный архив git, только в папку проекта для комиссии

Почему этому можно верить хотя бы частично:
- хэш коммита однозначно фиксирует содержимое: позже, показав код (вживую или bundle),
  студент не сможет подменить его, не изменив хэши из пакета;
- даты коммитов задаёт сам автор, а время пушей, запусков CI и создания PR/MR записывает сервер —
  их берём из API GitHub/GitLab;
- на защите вас могут попросить показать 2–3 коммита из пакета (git show <хэш> вживую).
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

SEP, REC = "\x1f", "\x1e"
BIG_COMMIT_LINES = 3000
LATE_DAYS = 3


# ---------------------------------------------------------------- git

def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout


def _mask_email(email):
    if "@" not in email:
        return email
    user, dom = email.split("@", 1)
    if dom.endswith("users.noreply.github.com"):
        return email
    return hashlib.sha256(email.lower().encode()).hexdigest()[:10] + "@" + dom


def _path_bucket(path):
    p = Path(path)
    top = p.parts[0] if len(p.parts) > 1 else "."
    return f"{top}/*{p.suffix}" if p.suffix else f"{top}/*"


def collect_git(repo, no_paths=False, no_messages=False):
    fmt = REC + SEP.join(["%H", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%P", "%G?", "%s"])
    raw = _git(repo, "-c", "core.quotePath=false", "log", "--all", "--date-order", "--no-renames", f"--format={fmt}", "--numstat")
    commits = []
    for chunk in raw.split(REC):
        chunk = chunk.strip("\n")
        if not chunk:
            continue
        head, _, stats = chunk.partition("\n") if "\n" in chunk else (chunk, "", "")
        parts = head.split(SEP)
        if len(parts) < 10:
            continue
        h, an, ae, ad, cn, ce, cd, par, sig, subj = parts[:10]
        files, added, deleted = Counter(), 0, 0
        for line in stats.splitlines():
            m = re.match(r"^(\d+|-)\t(\d+|-)\t(.+)$", line)
            if not m:
                continue
            a = int(m.group(1)) if m.group(1) != "-" else 0
            d = int(m.group(2)) if m.group(2) != "-" else 0
            added, deleted = added + a, deleted + d
            files[_path_bucket(m.group(3)) if no_paths else m.group(3)] += a + d
        commits.append({
            "sha": h, "author": an, "author_email": _mask_email(ae), "author_date": ad,
            "committer": cn, "committer_email": _mask_email(ce), "committer_date": cd,
            "parents": par.split(), "signature": sig, "subject": "" if no_messages else subj,
            "added": added, "deleted": deleted, "files_changed": len(files), "files": dict(files),
        })
    refs = []
    for line in _git(repo, "for-each-ref", "--format=%(refname)%09%(objectname)%09%(creatordate:iso-strict)",
                     "refs/heads", "refs/remotes", "refs/tags").splitlines():
        name, sha, date = (line.split("\t") + ["", ""])[:3]
        refs.append({"ref": name, "sha": sha, "date": date})
    remotes = {}
    for line in _git(repo, "remote", "-v").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            remotes[parts[0]] = re.sub(r"//[^@/]+@", "//", parts[1])  # убираем токен из URL
    return {"commits": commits, "refs": refs, "remotes": remotes,
            "head": _git(repo, "rev-parse", "HEAD").strip() if commits else None}


# ---------------------------------------------------------------- серверы

def _get(url, headers, timeout=30):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")), r.headers


def _paged(url, headers, key=None, limit=1000):
    out = []
    while url and len(out) < limit:
        data, hdr = _get(url, headers)
        items = data.get(key, []) if key else data
        out += items
        m = re.search(r'<([^>]+)>;\s*rel="next"', hdr.get("Link", "") or "")
        url = m.group(1) if m and items else None
    return out[:limit]


def _safe(fn, errors, name):
    try:
        return fn()
    except urllib.error.HTTPError as e:
        errors.append(f"{name}: HTTP {e.code}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        errors.append(f"{name}: {e}")
    return None


def collect_github(slug, token, no_messages=False):
    base = f"https://api.github.com/repos/{slug}"
    h = {"Accept": "application/vnd.github+json", "User-Agent": "nirkit-evidence"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    errors = []
    repo = _safe(lambda: _get(base, h)[0], errors, "repo") or {}
    act = _safe(lambda: _paged(f"{base}/activity?per_page=100", h), errors, "activity") or []
    runs = _safe(lambda: _paged(f"{base}/actions/runs?per_page=100", h, key="workflow_runs"), errors, "actions") or []
    pulls = _safe(lambda: _paged(f"{base}/pulls?state=all&per_page=100", h), errors, "pulls") or []
    rel = _safe(lambda: _paged(f"{base}/releases?per_page=100", h), errors, "releases") or []
    title = (lambda t: "" if no_messages else t)
    return {
        "host": "github", "project": slug, "errors": errors,
        "created_at": repo.get("created_at"), "pushed_at": repo.get("pushed_at"), "private": repo.get("private"),
        "pushes": [{"time": a.get("timestamp"), "type": a.get("activity_type"), "ref": a.get("ref"),
                    "before": a.get("before"), "after": a.get("after"),
                    "actor": (a.get("actor") or {}).get("login")} for a in act],
        "ci_runs": [{"time": r.get("run_started_at") or r.get("created_at"), "name": title(r.get("name", "")),
                     "sha": r.get("head_sha"), "conclusion": r.get("conclusion"), "event": r.get("event")} for r in runs],
        "merge_requests": [{"id": p.get("number"), "title": title(p.get("title", "")), "created_at": p.get("created_at"),
                            "merged_at": p.get("merged_at"), "author": (p.get("user") or {}).get("login")} for p in pulls],
        "releases": [{"tag": r.get("tag_name"), "published_at": r.get("published_at"),
                      "author": (r.get("author") or {}).get("login")} for r in rel],
    }


def collect_gitlab(project, token, host="https://gitlab.com", no_messages=False):
    pid = urllib.parse.quote(project, safe="")
    base = f"{host.rstrip('/')}/api/v4/projects/{pid}"
    h = {"User-Agent": "nirkit-evidence"}
    if token:
        h["PRIVATE-TOKEN"] = token
    errors = []
    repo = _safe(lambda: _get(base, h)[0], errors, "project") or {}
    ev = _safe(lambda: _paged(f"{base}/events?per_page=100", h), errors, "events") or []
    pipes = _safe(lambda: _paged(f"{base}/pipelines?per_page=100", h), errors, "pipelines") or []
    mrs = _safe(lambda: _paged(f"{base}/merge_requests?state=all&per_page=100", h), errors, "merge_requests") or []
    rel = _safe(lambda: _paged(f"{base}/releases?per_page=100", h), errors, "releases") or []
    title = (lambda t: "" if no_messages else t)
    pushes = []
    for e in ev:
        pd = e.get("push_data")
        if pd:
            pushes.append({"time": e.get("created_at"), "type": pd.get("action"), "ref": pd.get("ref"),
                           "before": pd.get("commit_from"), "after": pd.get("commit_to"),
                           "commits": pd.get("commit_count"), "actor": e.get("author_username")})
    return {
        "host": "gitlab", "project": project, "errors": errors,
        "created_at": repo.get("created_at"), "pushed_at": repo.get("last_activity_at"),
        "private": repo.get("visibility") != "public" if repo else None,
        "pushes": pushes,
        "ci_runs": [{"time": p.get("created_at"), "name": p.get("ref"), "sha": p.get("sha"),
                     "conclusion": p.get("status"), "event": p.get("source")} for p in pipes],
        "merge_requests": [{"id": m.get("iid"), "title": title(m.get("title", "")), "created_at": m.get("created_at"),
                            "merged_at": m.get("merged_at"), "author": (m.get("author") or {}).get("username")} for m in mrs],
        "releases": [{"tag": r.get("tag_name"), "published_at": r.get("released_at") or r.get("created_at"),
                      "author": (r.get("author") or {}).get("username")} for r in rel],
    }


def detect_remote(remotes):
    """origin → ('github', 'owner/repo') или ('gitlab', 'group/project', host)."""
    url = remotes.get("origin") or next(iter(remotes.values()), "")
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if m:
        return ("github", m.group(1), "https://api.github.com")
    m = re.search(r"(?:https?://|ssh://(?:[^@/]+@)?|git@)([^/:]+)(?::\d+(?=/))?[:/](.+?)(?:\.git)?/?$", url)
    if m and "gitlab" in m.group(1):
        return ("gitlab", m.group(2), f"https://{m.group(1)}")
    return None


# ---------------------------------------------------------------- анализ

def _d(s):
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def analyse(data, deadline=None, authors=None):
    commits = data["git"]["commits"]
    flags = []
    if not commits:
        return {"flags": ["В репозитории нет коммитов"], "authors": {}, "weeks": {}}
    total = sum(c["added"] + c["deleted"] for c in commits) or 1
    by_author = defaultdict(lambda: {"commits": 0, "lines": 0, "first": None, "last": None})
    weeks = Counter()
    for c in commits:
        a = by_author[c["author"]]
        a["commits"] += 1
        a["lines"] += c["added"] + c["deleted"]
        d = c["author_date"][:10]
        a["first"] = min(a["first"] or d, d)
        a["last"] = max(a["last"] or d, d)
        y, w, _ = _d(c["author_date"]).isocalendar()
        weeks[f"{y}-W{w:02d}"] += 1
        lines = c["added"] + c["deleted"]
        if lines >= BIG_COMMIT_LINES and len(c["parents"]) < 2:
            flags.append(f"Крупный коммит {c['sha'][:8]} ({c['author_date'][:10]}): {lines} строк, "
                         f"{c['files_changed']} файлов — {lines / total:.0%} всех изменений")
        gap = (_d(c["committer_date"]) - _d(c["author_date"])).days
        if gap > 14:
            flags.append(f"Коммит {c['sha'][:8]}: дата автора {c['author_date'][:10]}, коммитер {c['committer_date'][:10]} "
                         f"— история переписывалась (rebase, cherry-pick) или дата задана вручную")
    for name, a in by_author.items():
        a["share_lines"] = round(a["lines"] / total, 3)
    if len(by_author) > 1:
        top = max(by_author.items(), key=lambda kv: kv[1]["lines"])
        if top[1]["share_lines"] > 0.9:
            flags.append(f"{top[1]['share_lines']:.0%} строк у одного автора ({top[0]})")
    first = min(c["author_date"] for c in commits)[:10]
    last = max(c["author_date"] for c in commits)[:10]
    if deadline:
        dl = dt.date.fromisoformat(deadline)
        after = [c for c in commits if _d(c["author_date"]).date() > dl]
        rush = [c for c in commits if dl - dt.timedelta(days=LATE_DAYS) <= _d(c["author_date"]).date() <= dl]
        if first > deadline:
            flags.append(f"Вся история начинается после срока ({first})")
        if after:
            flags.append(f"{len(after)} коммитов после срока {deadline}")
        if commits and len(rush) / len(commits) > 0.5:
            flags.append(f"{len(rush)} из {len(commits)} коммитов — за {LATE_DAYS} дня до срока")
    srv = data.get("server")
    if srv:
        if srv.get("created_at") and deadline and srv["created_at"][:10] > deadline:
            flags.append(f"Репозиторий на сервере создан после срока ({srv['created_at'][:10]})")
        force = [p for p in srv.get("pushes", []) if p.get("type") == "force_push"]
        if force:
            flags.append(f"Принудительных пушей (force push): {len(force)} — история на сервере переписывалась")
        pushed = {p.get("after") for p in srv.get("pushes", []) if p.get("after")}
        if srv.get("pushes"):
            known = {c["sha"] for c in commits}
            if pushed and not (pushed & known):
                flags.append("Ни один пуш с сервера не совпадает с коммитами локального репозитория")
            if deadline:
                before = [p for p in srv["pushes"] if p.get("time") and p["time"][:10] <= deadline]
                if not before:
                    flags.append(f"На сервере нет ни одного пуша до срока {deadline}")
    if authors:
        known_lower = {x.lower() for x in authors}
        unknown = [n for n in by_author if n.lower() not in known_lower]
        if unknown:
            flags.append(f"Авторы, не указанные в 06_role.md: {', '.join(unknown)}")
    return {"flags": flags, "authors": dict(by_author), "weeks": dict(sorted(weeks.items())),
            "first": first, "last": last, "total_lines": total}


# ---------------------------------------------------------------- отчёт

def _cell(v):
    """Значение для ячейки md-таблицы: «|» и переводы строк не ломают таблицу."""
    return str(v).replace("|", "\\|").replace("\n", " ")


def to_markdown(data, an):
    g = data["git"]
    lines = [f"# Пакет доказательств по репозиторию", "",
             f"Собран: {data['collected_at']} · nirkit {data['nirkit']} · HEAD {str(g['head'])[:12]}",
             f"Коммитов: {len(g['commits'])} · веток и тегов: {len(g['refs'])} · период: {an.get('first')} — {an.get('last')}",
             "", "Код в пакет не входит. Хэши коммитов фиксируют содержимое: комиссия может выборочно сверить их на защите "
             "(`git show <хэш> --stat`) или по архиву `repo.bundle`.", ""]
    lines += ["## Красные флаги", ""]
    lines += [f"- {f}" for f in an["flags"]] or ["- не обнаружено"]
    lines += ["", "## Вклад авторов", "", "| Автор | Коммитов | Строк изменено | Доля строк | Первый | Последний |",
              "|---|---|---|---|---|---|"]
    for name, a in sorted(an["authors"].items(), key=lambda kv: -kv[1]["lines"]):
        lines.append(f"| {_cell(name)} | {a['commits']} | {a['lines']} | {a['share_lines']:.0%} | {a['first']} | {a['last']} |")
    lines += ["", "## Коммиты по неделям", "", "| Неделя | Коммитов |", "|---|---|"]
    lines += [f"| {w} | {n} |" for w, n in an["weeks"].items()]
    srv = data.get("server")
    lines += ["", "## Данные сервера", ""]
    if not srv:
        lines.append("Не собирались (нет токена или удалённого репозитория). Даты коммитов задаёт автор — "
                     "без данных сервера они не доказывают время работы.")
    else:
        lines += [f"- Хостинг: {srv['host']}, проект {srv['project']}",
                  f"- Создан на сервере: {srv.get('created_at')}, последняя активность: {srv.get('pushed_at')}",
                  f"- Пушей: {len(srv['pushes'])}, запусков CI: {len(srv['ci_runs'])}, "
                  f"PR/MR: {len(srv['merge_requests'])}, релизов: {len(srv['releases'])}"]
        if srv["errors"]:
            lines.append(f"- Не удалось получить: {'; '.join(srv['errors'])}")
        if srv["pushes"]:
            lines += ["", "### Пуши (время записано сервером)", "", "| Время | Тип | Ветка | Коммит | Кто |", "|---|---|---|---|---|"]
            for p in sorted(srv["pushes"], key=lambda p: p.get("time") or "")[-60:]:
                lines.append(f"| {p.get('time')} | {p.get('type')} | {_cell(p.get('ref'))} | {str(p.get('after'))[:8]} | "
                             f"{_cell(p.get('actor'))} |")
        if srv["merge_requests"]:
            lines += ["", "### PR / MR", "", "| № | Название | Создан | Слит | Автор |", "|---|---|---|---|---|"]
            for m in srv["merge_requests"][:60]:
                lines.append(f"| {m['id']} | {_cell(m['title'])} | {m['created_at']} | {m['merged_at']} | {_cell(m['author'])} |")
    lines += ["", "## Последние коммиты", "", "| Хэш | Дата автора | Автор | Строк | Файлов | Сообщение |",
              "|---|---|---|---|---|---|"]
    for c in g["commits"][:40]:
        lines.append(f"| {c['sha'][:8]} | {c['author_date'][:16]} | {_cell(c['author'])} | {c['added'] + c['deleted']} | "
                     f"{c['files_changed']} | {_cell(c['subject'][:60])} |")
    lines += ["", "## Как комиссия может проверить пакет", "",
              "1. Попросит показать 2–3 случайных коммита из таблицы: `git show <хэш> --stat`. Хэш фиксирует содержимое, подменить код нельзя.",
              "2. Время пушей, запусков CI и PR/MR записывает сервер; его можно открыть в веб-интерфейсе при показе экрана.",
              "3. Если вы приложили repo.bundle, комиссия проверит, что все коммиты из пакета в нём есть."]
    return "\n".join(lines) + "\n"


def _manifest(out):
    lines = []
    for p in sorted(out.iterdir()):
        if p.is_file() and p.name != "MANIFEST.sha256":
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}")
    (out / "MANIFEST.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_pack(repo, out, deadline=None, host=None, project=None, token=None, gitlab_host=None,
               no_paths=False, no_messages=False, bundle=False, authors=None, version="0"):
    repo, out = Path(repo), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    data = {"nirkit": version, "collected_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "deadline": deadline, "options": {"no_paths": no_paths, "no_messages": no_messages},
            "git": collect_git(repo, no_paths=no_paths, no_messages=no_messages), "server": None}
    if host is None and project is None:
        det = detect_remote(data["git"]["remotes"])
        if det:
            host, project, gitlab_host = det[0], det[1], det[2] if det[0] == "gitlab" else gitlab_host
    if host == "github" and project:
        data["server"] = collect_github(project, token or os.environ.get("GITHUB_TOKEN"), no_messages)
    elif host == "gitlab" and project:
        data["server"] = collect_gitlab(project, token or os.environ.get("GITLAB_TOKEN"),
                                        gitlab_host or "https://gitlab.com", no_messages)
    an = analyse(data, deadline=deadline, authors=authors)
    data["analysis"] = an
    (out / "evidence.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "evidence.md").write_text(to_markdown(data, an), encoding="utf-8")
    if bundle:
        _git(repo, "bundle", "create", str((out / "repo.bundle").resolve()), "--all")
    elif (out / "repo.bundle").exists():
        (out / "repo.bundle").unlink()  # архив от прошлой сборки не соответствует новому пакету
    _manifest(out)
    return data
