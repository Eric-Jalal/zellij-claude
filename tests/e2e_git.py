#!/usr/bin/env python3
"""Git in the bars, end to end. A real zellij client in a pty, in a throwaway session with its own
zellij-claude beside the real one (own state, config and watcher), a throwaway repository whose
"origin" is a bare repository reached through a stand-in for ssh, and a canned GitHub CLI.

  - the status bar shows the pane's folder, branch and pull request,
  - when main moves on, the bar shows how far behind the branch is,
  - with auto-update on, the branch is rebased by itself and the bar says so,
  - a conflict with main is shown in the status bar and on the tab, and nothing is touched,
  - Alt g opens the pane's menu, a key in it changes auto-update, q closes it, and closing it is
    not remembered as a closed pane,
  - pane mode shows the g and m keys,
  - Ctrl p m switches the memory of the Claude session in the pane off: the bar says so and the
    hook refuses that session's memory files.

usage: tests/e2e_git.py [--dev]     --dev: the plugins from plugins/target instead of the installed ones
"""
import argparse, json, os, re, stat, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harness import Client, ZC_PATH, load_zc  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--dev", action="store_true")
ap.add_argument("--session", default="zc-git-test")
opt = ap.parse_args()
NAME = opt.session
WORK = os.path.realpath(tempfile.mkdtemp(prefix="zc-e2e-git-"))
STATE = os.path.join(WORK, "state")
ZC = os.path.abspath(ZC_PATH)
results = []
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
ZC_ENV = {"ZELLIJ_CLAUDE_STATE": STATE, "ZELLIJ_CLAUDE_CONFIG": os.path.join(WORK, "config.ini"),
          "ZELLIJ_CLAUDE_ONLY": NAME, "ZELLIJ_CLAUDE_BIN": ZC, "ZELLIJ_CLAUDE_QUIET": "3",
          "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def check(label, ok, detail=""):
    results.append((label, bool(ok)))
    print(("PASS " if ok else "FAIL ") + label + ((" -- " + str(detail)) if detail and not ok else ""), flush=True)


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, env=GIT_ENV, capture_output=True, text=True, check=True).stdout.strip()


def write(path, text, executable=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def zc(*args):
    return subprocess.run([sys.executable, ZC] + list(args), env=dict(os.environ, **ZC_ENV),
                          capture_output=True, text=True)


def zellij_config():
    """The real config, or with --dev a default one patched for the freshly built plugins."""
    if not opt.dev:
        return os.path.expanduser("~/.config/zellij/config.kdl")
    plugins = os.path.join(HERE, "..", "plugins", "target", "wasm32-wasip1", "release")
    cfg = os.path.join(WORK, "config.kdl")
    with open(cfg, "w") as f:
        f.write(subprocess.run(["zellij", "setup", "--dump-config"], capture_output=True, text=True).stdout)
        f.write('show_release_notes false\nshow_startup_tips false\ntheme "catppuccin-mocha"\n')
    subprocess.run([sys.executable, os.path.join(HERE, "..", "install", "patch_config.py"), cfg,
                    "--plugins", plugins], check=True)
    subprocess.run([sys.executable, os.path.join(HERE, "..", "install", "permissions.py"), "add",
                    os.path.realpath(plugins)], check=True)
    return cfg


# ---------------------------------------------------------------- a repository with a remote
REMOTES = os.path.join(WORK, "remotes")
sh(WORK, "git", "init", "-q", "--bare", "-b", "main", os.path.join(REMOTES, "acme", "app.git"))
write(os.path.join(WORK, "fake-ssh"), '#!/bin/sh\n# stands in for ssh: runs what git asks for here\n'
      'cd "%s" || exit 1\nfor last; do :; done\neval "$last"\n' % REMOTES, executable=True)
URL = "git@git.example.test:acme/app.git"


def clone(name):
    path = os.path.join(WORK, name)
    subprocess.run(["git", "-c", "core.sshCommand=" + os.path.join(WORK, "fake-ssh"), "clone", "-q", URL, path],
                   env=GIT_ENV, check=True, capture_output=True)
    sh(path, "git", "config", "core.sshCommand", os.path.join(WORK, "fake-ssh"))
    return path


def commit(repo, name, text, message):
    write(os.path.join(repo, name), text)
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-q", "-m", message)


seed = clone("seed")
commit(seed, "a.txt", "one\ntwo\nthree\n", "first")
sh(seed, "git", "push", "-q", "origin", "HEAD:main")
repo = clone("app")
sh(repo, "git", "remote", "set-head", "origin", "main")
sh(repo, "git", "checkout", "-q", "-b", "feat/e2e")
commit(repo, "mine.txt", "mine\n", "my work")

write(os.path.join(WORK, "fake-cli"), '#!/bin/sh\ncat "%s/pr.json"\n' % WORK, executable=True)
write(os.path.join(WORK, "pr.json"), json.dumps([
    {"number": 12, "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
     "url": "https://git.example.test/acme/app/pull/12", "title": "t", "baseRefName": "main", "headRefOid": "x",
     "reviewDecision": "", "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}],
     "updatedAt": "2026-01-01T00:00:00Z"}]))
write(ZC_ENV["ZELLIJ_CLAUDE_CONFIG"], "[ui]\nicons = nerd\n[git]\nupdate = off\nfetch_every = 10\npr_every = 10\n"
      "[remotes]\n* = pr=%s\n" % os.path.join(WORK, "fake-cli"))

# ---------------------------------------------------------------- the session
c = Client(zellij_config(), NAME, cols=200, rows=30, cwd=repo, env=ZC_ENV)


def bar():
    return c.row(-1) if c.screen is not None else c.text(0)[-2000:]


def top():
    return c.row(0) if c.screen is not None else c.text(0)[-2000:]


def wait_for(what, where, secs):
    """Pumps until `what` (a regex) shows in where(); returns whether it did."""
    end = time.time() + secs
    while time.time() < end:
        c.pump(0.5)
        if re.search(what, where()):
            return True
    return False


try:
    check("status bar: the pane's folder and branch", wait_for(r"app .*feat/e2e", bar, 25), bar())
    check("status bar: the pull request", wait_for(r"#12", bar, 25), bar())
    check("status bar: nothing behind yet", "↓" not in bar(), bar())

    # main moves on
    commit(seed, "b.txt", "from main\n", "main moves")
    sh(seed, "git", "push", "-q", "origin", "HEAD:main")
    check("status bar: behind main after the next fetch", wait_for(r"↓1 behind main", bar, 30), bar())
    tip = sh(repo, "git", "rev-parse", "HEAD")
    c.pump(5)
    check("auto-update off: the branch is left alone", sh(repo, "git", "rev-parse", "HEAD") == tip)

    # auto-update on: rebased by itself (the branch was never pushed)
    zc("auto", "auto", repo)
    check("auto-update on: the bar says rebased", wait_for(r"rebased \d+s ago", bar, 30), bar())
    check("auto-update on: main's commit is in, no merge commit",
          sh(repo, "git", "merge-base", "--is-ancestor", "origin/main", "HEAD") == ""
          and sh(repo, "git", "rev-list", "--merges", "--count", "HEAD") == "0")
    check("auto-update on: the old tip is kept", sh(repo, "git", "rev-parse", "refs/zellij-claude/backup/feat/e2e") == tip)
    check("status bar: no longer behind", "↓1 behind main" not in bar(), bar())

    # a conflict: shown, nothing touched
    commit(repo, "a.txt", "one\nMINE\nthree\n", "my change to a")
    sh(seed, "git", "pull", "-q", "origin", "main")
    commit(seed, "a.txt", "one\nTHEIRS\nthree\n", "their change to a")
    sh(seed, "git", "push", "-q", "origin", "HEAD:main")
    tip = sh(repo, "git", "rev-parse", "HEAD")
    check("conflict: the status bar says so", wait_for(r"conflicts with main", bar, 30), bar())
    check("conflict: a mark on the tab", wait_for("\uf071", top, 10), top())
    c.pump(6)
    check("conflict: the branch is untouched", sh(repo, "git", "rev-parse", "HEAD") == tip
          and sh(repo, "git", "status", "--porcelain") == "")

    # the menu
    c.key(b"\x1bg", 0.5)
    seen = wait_for(r"Auto-update", lambda: "\n".join(c.rows()) if c.screen is not None else c.text(), 10)
    check("Alt g opens the pane's menu", seen, c.text()[-600:])
    screen = "\n".join(c.rows()) if c.screen is not None else c.text()
    check("menu: the conflict and the keys", "conflicts in a.txt" in screen and "update from main now" in screen, screen[-1200:])
    c.key(b"a", 2.0)
    check("menu: a key changes auto-update for this repository",
          json.load(open(os.path.join(STATE, "git", "prefs.json")))[repo]["update"] == "rebase")
    c.key(b"q", 2.5)
    names = c.action("dump-layout").stdout
    check("menu: q closes it", 'name="zellij-claude"' not in names, names[-400:])
    closed = json.load(open(os.path.join(STATE, "closed", NAME + ".json"))) if os.path.exists(
        os.path.join(STATE, "closed", NAME + ".json")) else []
    check("menu: closing it is not remembered as a closed pane", not closed, closed)

    c.key(b"\x10", 1.0)  # Ctrl p
    check("pane mode: the git and memory keys", re.search(r"g git", bar()) and re.search(r"m (claude )?memory", bar()), bar())
    c.key(b"\x1b", 0.5)

    # Claude's memory: a snapshot says the pane runs a Claude session
    sid = "0e2e0e2e-0000-4000-8000-000000000001"
    born = load_zc().server_id(NAME)
    write(os.path.join(STATE, "sessions", NAME, "0-%d.json" % born), json.dumps({
        "server_pid": 0, "server_start": time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(born)),
        "name": NAME, "at": time.time(),
        "panes": {"0": {"session_id": sid, "cwd": repo, "pid": 0, "args": "claude"}}}))
    check("status bar: a Claude pane shows its memory", wait_for(r"memory on", bar, 15), bar())
    c.key(b"\x10", 0.5)
    c.key(b"m", 0.5)
    check("Ctrl p m: the bar says memory off", wait_for(r"memory off", bar, 15), bar())
    pref = os.path.join(STATE, "memory", "sessions", sid + ".json")
    check("Ctrl p m: off for that session", os.path.exists(pref) and json.load(open(pref))["on"] is False)
    event = {"hook_event_name": "PreToolUse", "session_id": sid, "tool_name": "Write",
             "tool_input": {"file_path": os.path.expanduser("~/.claude/projects/-x/memory/MEMORY.md")}}
    answer = subprocess.run([sys.executable, ZC, "hook"], input=json.dumps(event), capture_output=True,
                            text=True, env=dict(os.environ, **ZC_ENV)).stdout
    check("memory off: the hook refuses that session's memory files", '"deny"' in answer, answer)
    event["session_id"] = "another-session"
    answer = subprocess.run([sys.executable, ZC, "hook"], input=json.dumps(event), capture_output=True,
                            text=True, env=dict(os.environ, **ZC_ENV)).stdout
    check("memory off: other sessions are not touched", answer.strip() == "", answer)
    if c.screen is not None and os.environ.get("ZC_SHOT"):
        c.png(os.environ["ZC_SHOT"])
finally:
    c.close()
    # the session's own watcher: by the pid it wrote, after a look at what that pid is
    try:
        pid = int(open(os.path.join(STATE, "watch.lock")).read().split()[0])
        what = subprocess.run(["ps", "-p", str(pid), "-o", "args="], capture_output=True, text=True).stdout
        if ZC in what and what.rstrip().endswith("watch"):
            os.kill(pid, 15)
    except (OSError, ValueError, IndexError):
        pass

print("SUMMARY %d/%d passed" % (sum(ok for _, ok in results), len(results)))
print("(left for a look: %s)" % WORK if not all(ok for _, ok in results) else "", end="")
sys.exit(0 if all(ok for _, ok in results) else 1)
