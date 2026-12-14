"""Пакет доказательств по репозиторию: git-метаданные, данные сервера (моки), флаги, проверка пакета, CLI."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (sys.path)

from nirkit import cli, evidence

DEADLINE = "2026-11-15"
ALICE = ("Alice", "alice@secret-mail.ru")
BOB = ("Bob", "bob.private@corp.example")
SECRET_TOKEN = "tok3nSECRETvalue"


def _env():
    env = dict(os.environ)
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"})
    return env


def git(repo, *args, env=None):
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                        "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
                       capture_output=True, text=True, env=env or _env())
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


def make_repo(path, commits):
    """commits: список (автор, дата автора, дата коммитера|None, {файл: строк}, сообщение). Возвращает хэши."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q")
    shas = []
    for (name, email), adate, cdate, files, msg in commits:
        for f, n in files.items():
            p = path / f
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as fh:
                fh.writelines(f"{f} line {i}\n" for i in range(n))
        git(path, "add", "-A")
        env = _env()
        env.update({"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name,
                    "GIT_COMMITTER_EMAIL": email, "GIT_AUTHOR_DATE": adate + "T12:00:00+03:00",
                    "GIT_COMMITTER_DATE": (cdate or adate) + "T12:00:00+03:00"})
        git(path, "commit", "-q", "-m", msg, env=env)
        shas.append(git(path, "rev-parse", "HEAD"))
    return shas


MAIN_COMMITS = [
    (ALICE, "2026-10-01", None, {"src/app.py": 10}, "init app"),
    (BOB, "2026-10-05", None, {"docs/notes.md": 3}, "bob notes"),
    (ALICE, "2026-10-10", None, {"src/big.py": 3500}, "giant dump"),
    (ALICE, "2026-09-01", "2026-10-20", {"src/app.py": 1}, "backdated fix"),
    (BOB, "2026-11-20", None, {"README": 2}, "after deadline"),
]


class Fixture:
    tmp = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="nirkit-ev-"))
        cls.main = cls.tmp / "main"
        cls.shas = make_repo(cls.main, MAIN_COMMITS)
        git(cls.main, "remote", "add", "origin", f"https://user:{SECRET_TOKEN}@github.com/o/r.git")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


class CollectGitTest(Fixture, unittest.TestCase):
    def setUp(self):
        self.g = evidence.collect_git(self.main)
        self.by_sha = {c["sha"]: c for c in self.g["commits"]}

    def test_numstat_attributed_to_own_commit(self):
        expected = [10, 3, 3500, 1, 2]
        for sha, n in zip(self.shas, expected):
            c = self.by_sha[sha]
            self.assertEqual((c["added"], c["deleted"]), (n, 0), c["subject"])
            self.assertEqual(c["files_changed"], 1)
        self.assertEqual(self.by_sha[self.shas[1]]["files"], {"docs/notes.md": 3})
        self.assertEqual(self.by_sha[self.shas[2]]["files"], {"src/big.py": 3500})

    def test_metadata(self):
        self.assertEqual(len(self.g["commits"]), 5)
        self.assertEqual(self.g["head"], self.shas[-1])
        c = self.by_sha[self.shas[3]]
        self.assertTrue(c["author_date"].startswith("2026-09-01"))
        self.assertTrue(c["committer_date"].startswith("2026-10-20"))
        self.assertEqual(c["parents"], [self.shas[2]])
        self.assertIn("refs/heads/main", [r["ref"] for r in self.g["refs"]])

    def test_emails_masked(self):
        c = self.by_sha[self.shas[0]]
        self.assertNotIn("alice@", c["author_email"])
        self.assertTrue(c["author_email"].endswith("@secret-mail.ru"))
        self.assertEqual(evidence._mask_email("ALICE@secret-mail.ru"), c["author_email"])
        noreply = "123+a@users.noreply.github.com"
        self.assertEqual(evidence._mask_email(noreply), noreply)

    def test_remote_credentials_stripped(self):
        self.assertEqual(self.g["remotes"]["origin"], "https://github.com/o/r.git")
        self.assertNotIn(SECRET_TOKEN, json.dumps(self.g))

    def test_no_paths(self):
        g = evidence.collect_git(self.main, no_paths=True)
        files = {k for c in g["commits"] for k in c["files"]}
        self.assertEqual(files, {"src/*.py", "docs/*.md", "./*"})
        self.assertNotIn("big.py", json.dumps(g))

    def test_no_messages(self):
        g = evidence.collect_git(self.main, no_messages=True)
        self.assertEqual({c["subject"] for c in g["commits"]}, {""})

    def test_non_ascii_paths_not_quoted(self):
        tmp = self.tmp / "cyr"
        make_repo(tmp, [(ALICE, "2026-10-01", None, {"документы/план.md": 2}, "план")])
        g = evidence.collect_git(tmp)
        self.assertEqual(g["commits"][0]["files"], {"документы/план.md": 2})
        g = evidence.collect_git(tmp, no_paths=True)
        self.assertEqual(g["commits"][0]["files"], {"документы/*.md": 2})

    def test_empty_repo(self):
        tmp = self.tmp / "empty"
        tmp.mkdir()
        git(tmp, "init", "-q")
        g = evidence.collect_git(tmp)
        self.assertEqual(g["commits"], [])
        self.assertIsNone(g["head"])
        an = evidence.analyse({"git": g}, deadline=DEADLINE)
        self.assertEqual(an["flags"], ["В репозитории нет коммитов"])


class AnalyseGitTest(Fixture, unittest.TestCase):
    def flags(self, repo, deadline=DEADLINE, authors=None):
        data = {"git": evidence.collect_git(repo), "server": None}
        return evidence.analyse(data, deadline=deadline, authors=authors)

    def test_main_repo_flags(self):
        an = self.flags(self.main)
        text = "\n".join(an["flags"])
        self.assertIn(f"Крупный коммит {self.shas[2][:8]}", text)
        self.assertIn(f"Коммит {self.shas[3][:8]}: дата автора 2026-09-01, коммитер 2026-10-20", text)
        self.assertIn("строк у одного автора (Alice)", text)
        self.assertIn(f"1 коммитов после срока {DEADLINE}", text)
        self.assertNotIn("Вся история начинается после срока", text)
        self.assertNotIn("до срока", text)
        self.assertEqual(an["authors"]["Alice"]["lines"], 3511)
        self.assertEqual(an["authors"]["Bob"]["lines"], 5)
        self.assertEqual(an["authors"]["Alice"]["commits"], 3)
        self.assertAlmostEqual(an["authors"]["Alice"]["share_lines"] + an["authors"]["Bob"]["share_lines"], 1, 2)
        self.assertEqual(an["first"], "2026-09-01")
        self.assertEqual(an["last"], "2026-11-20")
        self.assertEqual(an["total_lines"], 3516)

    def test_no_deadline_no_deadline_flags(self):
        text = "\n".join(self.flags(self.main, deadline=None)["flags"])
        self.assertNotIn("срок", text)

    def test_history_after_deadline(self):
        repo = self.tmp / "late"
        make_repo(repo, [(ALICE, "2026-11-20", None, {"a.py": 5}, "a"), (ALICE, "2026-11-21", None, {"a.py": 5}, "b")])
        text = "\n".join(self.flags(repo)["flags"])
        self.assertIn("Вся история начинается после срока (2026-11-20)", text)
        self.assertIn("2 коммитов после срока", text)

    def test_rush_before_deadline(self):
        repo = self.tmp / "rush"
        make_repo(repo, [(BOB, "2026-10-01", None, {"a.py": 5}, "a"),
                         (BOB, "2026-11-12", None, {"a.py": 5}, "b"),
                         (BOB, "2026-11-14", None, {"a.py": 5}, "c"),
                         (BOB, "2026-11-15", None, {"a.py": 5}, "d")])
        an = self.flags(repo)
        text = "\n".join(an["flags"])
        self.assertIn("3 из 4 коммитов — за 3 дня до срока", text)
        self.assertNotIn("после срока", text)
        self.assertNotIn("строк у одного автора", text)  # единственный автор — не флаг

    def test_authors_from_role(self):
        self.assertFalse([f for f in self.flags(self.main, authors={"alice", "Bob"})["flags"] if "06_role" in f])
        text = "\n".join(self.flags(self.main, authors={"Alice"})["flags"])
        self.assertIn("Авторы, не указанные в 06_role.md: Bob", text)


# ---------------------------------------------------------------- сервер (моки)

class FakeResp:
    def __init__(self, data, headers=None):
        self._body = json.dumps(data).encode("utf-8")
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeServer:
    def __init__(self, routes):
        self.routes, self.requests = routes, []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        r = self.routes.get(req.full_url)
        if r is None:
            raise AssertionError(f"неожиданный запрос {req.full_url}")
        if isinstance(r, Exception):
            raise r
        return FakeResp(*r)


GH = "https://api.github.com/repos/o/r"
GH_ROUTES = {
    GH: ({"created_at": "2026-09-01T10:00:00Z", "pushed_at": "2026-11-20T10:00:00Z", "private": True},),
    f"{GH}/activity?per_page=100": (
        [{"timestamp": "2026-10-01T10:00:00Z", "activity_type": "push", "ref": "refs/heads/main",
          "before": "0" * 40, "after": "a" * 40, "actor": {"login": "alice"}}],
        {"Link": '<https://api.github.com/repositories/1/activity?per_page=100&after=X>; rel="next", '
                 '<https://api.github.com/repositories/1/activity?per_page=100&last=1>; rel="last"'}),
    "https://api.github.com/repositories/1/activity?per_page=100&after=X": (
        [{"timestamp": "2026-10-21T10:00:00Z", "activity_type": "force_push", "ref": "refs/heads/main",
          "before": "a" * 40, "after": "b" * 40, "actor": {"login": "alice"}},
         {"timestamp": "2026-10-22T10:00:00Z", "activity_type": "push", "ref": "refs/heads/main",
          "before": "b" * 40, "after": "c" * 40, "actor": None}],),
    f"{GH}/actions/runs?per_page=100": (
        {"total_count": 1, "workflow_runs": [{"run_started_at": "2026-10-01T10:05:00Z", "name": "CI secret name",
                                              "head_sha": "a" * 40, "conclusion": "success", "event": "push"}]},),
    f"{GH}/pulls?state=all&per_page=100": urllib.error.HTTPError(f"{GH}/pulls", 404, "Not Found", {}, None),
    f"{GH}/releases?per_page=100": ([{"tag_name": "v1", "published_at": "2026-11-01T00:00:00Z",
                                      "author": {"login": "bob"}}],),
}

GL = "https://gitlab.example.ru/api/v4/projects/grp%2Fsub%2Fproj"
GL_ROUTES = {
    GL: ({"created_at": "2026-11-20T10:00:00Z", "last_activity_at": "2026-11-21T10:00:00Z", "visibility": "private"},),
    f"{GL}/events?per_page=100": (
        [{"created_at": "2026-11-20T11:00:00Z", "author_username": "alice",
          "push_data": {"action": "pushed", "ref": "main", "commit_from": None, "commit_to": "d" * 40,
                        "commit_count": 3}},
         {"created_at": "2026-11-20T11:01:00Z", "author_username": "alice", "push_data": None}],
        {"Link": f'<{GL}/events?page=2&per_page=100>; rel="next"'}),
    f"{GL}/events?page=2&per_page=100": (
        [{"created_at": "2026-11-21T09:00:00Z", "author_username": "bob",
          "push_data": {"action": "pushed", "ref": "dev", "commit_from": "d" * 40, "commit_to": "e" * 40,
                        "commit_count": 1}}],),
    f"{GL}/pipelines?per_page=100": ([{"created_at": "2026-11-20T11:02:00Z", "ref": "main", "sha": "d" * 40,
                                       "status": "success", "source": "push"}],),
    f"{GL}/merge_requests?state=all&per_page=100": (
        [{"iid": 7, "title": "Секретная фича", "created_at": "2026-11-20T12:00:00Z", "merged_at": None,
          "author": {"username": "bob"}}],),
    f"{GL}/releases?per_page=100": urllib.error.URLError("connection refused"),
}


class ServerTest(unittest.TestCase):
    def test_github(self):
        srv = FakeServer(GH_ROUTES)
        with mock.patch.object(evidence.urllib.request, "urlopen", srv):
            d = evidence.collect_github("o/r", "ghp_TEST")
        for req in srv.requests:
            self.assertEqual(req.get_header("Authorization"), "Bearer ghp_TEST")
            self.assertIsNone(req.get_header("Private-token"))
        self.assertEqual(d["errors"], ["pulls: HTTP 404"])
        self.assertEqual(len(d["pushes"]), 3)  # две страницы
        self.assertEqual([p["type"] for p in d["pushes"]], ["push", "force_push", "push"])
        self.assertIsNone(d["pushes"][2]["actor"])
        self.assertEqual(d["ci_runs"][0]["sha"], "a" * 40)
        self.assertEqual(d["ci_runs"][0]["name"], "CI secret name")
        self.assertEqual(d["merge_requests"], [])
        self.assertEqual(d["releases"][0]["tag"], "v1")
        self.assertEqual(d["created_at"], "2026-09-01T10:00:00Z")
        self.assertTrue(d["private"])

        an = evidence.analyse({"git": {"commits": [_commit("a" * 40, "2026-10-01")]}, "server": d}, deadline=DEADLINE)
        text = "\n".join(an["flags"])
        self.assertIn("Принудительных пушей (force push): 1", text)
        self.assertNotIn("Ни один пуш", text)
        self.assertNotIn("нет ни одного пуша до срока", text)
        self.assertNotIn("создан после срока", text)

    def test_github_no_token_no_messages(self):
        srv = FakeServer(GH_ROUTES)
        with mock.patch.object(evidence.urllib.request, "urlopen", srv):
            d = evidence.collect_github("o/r", None, no_messages=True)
        self.assertTrue(all(r.get_header("Authorization") is None for r in srv.requests))
        self.assertEqual(d["ci_runs"][0]["name"], "")

    def test_gitlab(self):
        srv = FakeServer(GL_ROUTES)
        with mock.patch.object(evidence.urllib.request, "urlopen", srv):
            d = evidence.collect_gitlab("grp/sub/proj", "glpat-TEST", host="https://gitlab.example.ru/",
                                        no_messages=True)
        urls = [r.full_url for r in srv.requests]
        self.assertEqual(urls[0], GL)
        self.assertTrue(all(u.startswith(GL) for u in urls))
        for req in srv.requests:
            self.assertEqual(req.get_header("Private-token"), "glpat-TEST")
            self.assertIsNone(req.get_header("Authorization"))
        self.assertEqual(len(d["pushes"]), 2)  # событие без push_data пропущено, вторая страница учтена
        self.assertEqual(d["pushes"][1]["after"], "e" * 40)
        self.assertEqual(d["pushes"][0]["commits"], 3)
        self.assertEqual(len(d["errors"]), 1)
        self.assertTrue(d["errors"][0].startswith("releases:"))
        self.assertEqual(d["merge_requests"][0]["title"], "")
        self.assertEqual(d["merge_requests"][0]["id"], 7)
        self.assertTrue(d["private"])

        an = evidence.analyse({"git": {"commits": [_commit("1" * 40, "2026-10-01")]}, "server": d}, deadline=DEADLINE)
        text = "\n".join(an["flags"])
        self.assertIn("Репозиторий на сервере создан после срока (2026-11-20)", text)
        self.assertIn(f"На сервере нет ни одного пуша до срока {DEADLINE}", text)
        self.assertIn("Ни один пуш с сервера не совпадает", text)

    def test_gitlab_project_unavailable(self):
        routes = dict(GL_ROUTES)
        routes[GL] = urllib.error.HTTPError(GL, 404, "Not Found", {}, None)
        with mock.patch.object(evidence.urllib.request, "urlopen", FakeServer(routes)):
            d = evidence.collect_gitlab("grp/sub/proj", None, host="https://gitlab.example.ru")
        self.assertIn("project: HTTP 404", d["errors"])
        self.assertIsNone(d["private"])
        self.assertEqual(len(d["pushes"]), 2)

    def test_detect_remote(self):
        cases = {
            "https://github.com/o/r.git": ("github", "o/r", "https://api.github.com"),
            "https://github.com/o/r": ("github", "o/r", "https://api.github.com"),
            "git@github.com:o/r.git": ("github", "o/r", "https://api.github.com"),
            "ssh://git@github.com/o/r.git": ("github", "o/r", "https://api.github.com"),
            "https://github.com/o/my.site.git": ("github", "o/my.site", "https://api.github.com"),
            "https://gitlab.com/grp/sub/proj.git": ("gitlab", "grp/sub/proj", "https://gitlab.com"),
            "git@gitlab.com:grp/proj.git": ("gitlab", "grp/proj", "https://gitlab.com"),
            "https://gitlab.example.ru/team/proj.git": ("gitlab", "team/proj", "https://gitlab.example.ru"),
            "git@gitlab.example.ru:team/proj.git": ("gitlab", "team/proj", "https://gitlab.example.ru"),
            "ssh://git@gitlab.example.ru:2222/team/proj.git": ("gitlab", "team/proj", "https://gitlab.example.ru"),
        }
        for url, exp in cases.items():
            self.assertEqual(evidence.detect_remote({"origin": url}), exp, url)
        self.assertIsNone(evidence.detect_remote({"origin": "https://bitbucket.org/o/r.git"}))
        self.assertIsNone(evidence.detect_remote({}))
        self.assertEqual(evidence.detect_remote({"upstream": "git@github.com:x/y.git"})[1], "x/y")

    def test_no_pushes_no_push_flags(self):
        an = evidence.analyse({"git": {"commits": [_commit("1" * 40, "2026-10-01")]},
                               "server": {"pushes": [], "created_at": None}}, deadline=DEADLINE)
        self.assertEqual(an["flags"], [])


def _commit(sha, date, author="A", lines=1):
    return {"sha": sha, "author": author, "author_date": date + "T12:00:00+03:00",
            "committer_date": date + "T12:00:00+03:00", "added": lines, "deleted": 0, "files_changed": 1,
            "parents": [], "subject": "x"}


# ---------------------------------------------------------------- пакет

def read_manifest(out):
    rows = {}
    for line in (out / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        rows[name] = digest
    return rows


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PackTest(Fixture, unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp(prefix="nirkit-pack-"))

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def test_offline_pack_contents(self):
        data = evidence.build_pack(self.main, self.out, deadline=DEADLINE, host="none")
        self.assertIsNone(data["server"])
        self.assertEqual({p.name for p in self.out.iterdir()}, {"evidence.json", "evidence.md", "MANIFEST.sha256"})
        for name in ("evidence.json", "evidence.md"):
            text = (self.out / name).read_text(encoding="utf-8")
            for raw in (ALICE[1], BOB[1], SECRET_TOKEN):
                self.assertNotIn(raw, text, name)
        md = (self.out / "evidence.md").read_text(encoding="utf-8")
        self.assertIn("## Красные флаги", md)
        self.assertIn("Крупный коммит", md)
        self.assertIn("Не собирались", md)
        saved = json.loads((self.out / "evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["deadline"], DEADLINE)
        self.assertEqual(len(saved["git"]["commits"]), 5)
        self.assertEqual(saved["analysis"]["flags"], data["analysis"]["flags"])

    def test_manifest_hashes(self):
        evidence.build_pack(self.main, self.out, host="none")
        man = read_manifest(self.out)
        self.assertEqual(set(man), {"evidence.json", "evidence.md"})
        for name, digest in man.items():
            self.assertEqual(digest, sha256(self.out / name), name)

    def test_auto_detect_github_with_mock(self):
        with mock.patch.object(evidence.urllib.request, "urlopen", FakeServer(GH_ROUTES)), \
                mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_ENV"}):
            data = evidence.build_pack(self.main, self.out, deadline=DEADLINE)
        self.assertEqual(data["server"]["project"], "o/r")
        md = (self.out / "evidence.md").read_text(encoding="utf-8")
        self.assertIn("Пуши (время записано сервером)", md)
        self.assertIn("pulls: HTTP 404", md)
        self.assertNotIn("ghp_ENV", (self.out / "evidence.json").read_text(encoding="utf-8"))

    def test_no_messages_no_paths_pack(self):
        evidence.build_pack(self.main, self.out, host="none", no_paths=True, no_messages=True)
        text = (self.out / "evidence.json").read_text(encoding="utf-8") + (self.out / "evidence.md").read_text(
            encoding="utf-8")
        for secret in ("giant dump", "backdated fix", "big.py", "notes.md"):
            self.assertNotIn(secret, text)

    def test_markdown_table_escaping(self):
        repo = self.tmp / "pipes"
        make_repo(repo, [(("Eve | Mallory", "e@x.ru"), "2026-10-01", None, {"a.py": 1}, "fix | break table")])
        evidence.build_pack(repo, self.out, host="none")
        md = (self.out / "evidence.md").read_text(encoding="utf-8")
        row = next(line for line in md.splitlines() if "break table" in line)
        self.assertEqual(row.count("|") - row.count("\\|"), 7)

    def test_bundle_contains_all_commits(self):
        evidence.build_pack(self.main, self.out, host="none", bundle=True)
        bundle = self.out / "repo.bundle"
        self.assertTrue(bundle.exists())
        self.assertEqual(read_manifest(self.out)["repo.bundle"], sha256(bundle))
        clone = self.tmp / "from-bundle"
        subprocess.run(["git", "clone", "-q", "--mirror", str(bundle), str(clone)], check=True, env=_env())
        for sha in self.shas:
            r = subprocess.run(["git", "-C", str(clone), "cat-file", "-e", sha + "^{commit}"], env=_env())
            self.assertEqual(r.returncode, 0, sha)
        shutil.rmtree(clone)

    def test_rebuild_without_bundle_drops_stale_bundle(self):
        evidence.build_pack(self.main, self.out, host="none", bundle=True)
        evidence.build_pack(self.main, self.out, host="none")
        self.assertFalse((self.out / "repo.bundle").exists())
        self.assertNotIn("repo.bundle", read_manifest(self.out))


# ---------------------------------------------------------------- CLI

def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cli.main([str(x) for x in argv])
    return code, buf.getvalue()


class CliEvidenceTest(Fixture, unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp(prefix="nirkit-cli-")) / "pack"

    def tearDown(self):
        shutil.rmtree(self.out.parent, ignore_errors=True)

    def test_evidence_offline(self):
        with mock.patch.object(evidence.urllib.request, "urlopen", side_effect=AssertionError("сеть")):
            code, out = run("evidence", self.main, "--out", self.out, "--offline", "--deadline", DEADLINE)
        self.assertEqual(code, 0, out)
        self.assertIn("Пакет собран", out)
        self.assertIn("данные сервера: нет", out)
        self.assertIn("Красные флаги:", out)
        self.assertIn("Крупный коммит", out)
        self.assertIn("после срока", out)
        self.assertTrue((self.out / "MANIFEST.sha256").exists())

    def test_bundle_flag(self):
        code, _ = run("evidence", self.main, "--out", self.out, "--offline", "--bundle")
        self.assertEqual(code, 0)
        self.assertIn("repo.bundle", read_manifest(self.out))

    def test_role_authors(self):
        role = self.out.parent / "06_role.md"
        role.write_text("# Роль\n\n- Аккаунты git, под которыми я коммичу: Alice\n"
                        "- Другие авторы в репозитории и их роль: Bob — документы и экономика; "
                        "ИИ-ассистент — каркас тестов, см. 13_ai_usage.md\n", encoding="utf-8")
        code, out = run("evidence", self.main, "--out", self.out, "--offline", "--role", role)
        self.assertEqual(code, 0)
        self.assertNotIn("06_role.md", out)
        role.write_text("- Аккаунты git, под которыми я коммичу: Alice\n", encoding="utf-8")
        code, out = run("evidence", self.main, "--out", self.out, "--offline", "--role", role)
        self.assertIn("Авторы, не указанные в 06_role.md: Bob", out)

    def test_not_a_repo(self):
        code, out = run("evidence", self.out.parent, "--out", self.out, "--offline")
        self.assertEqual(code, 2)
        self.assertIn("Ошибка", out)

    def test_bad_deadline(self):
        code, out = run("evidence", self.main, "--out", self.out, "--offline", "--deadline", "15.11.2026")
        self.assertEqual(code, 2)
        self.assertIn("ГГГГ-ММ-ДД", out)


if __name__ == "__main__":
    unittest.main()
