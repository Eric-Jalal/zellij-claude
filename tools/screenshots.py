#!/usr/bin/env python3
"""Makes the README's pictures from a real zellij session.

A throwaway session with its own zellij-claude (state, config, watcher) is set up as a small
scene: two repositories with a stand-in remote, a canned GitHub CLI, a pane that looks like a
Claude Code session. The terminal's output is fed to a terminal emulator and painted to PNG.

    pip install pyte pillow
    tools/screenshots.py [--dev] [--out docs] [--font /path/to/NerdFontMono-Regular.ttf]

--dev uses the plugins from plugins/target instead of the installed ones.
"""
import argparse, json, os, stat, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
from harness import Client, ZC_PATH, load_zc  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--dev", action="store_true")
ap.add_argument("--out", default=os.path.join(HERE, "..", "docs"))
ap.add_argument("--font")
opt = ap.parse_args()
NAME = "dev"  # the session's name shows in the pictures
if NAME in subprocess.run(["zellij", "list-sessions", "-n", "-s"], capture_output=True, text=True).stdout.split():
    sys.exit("a session called %r exists; the pictures need that name for a throwaway one" % NAME)
SESSION = NAME
WORK = os.path.realpath(tempfile.mkdtemp(prefix="zc-shots-"))
STATE = os.path.join(WORK, "state")
ZC = os.path.abspath(ZC_PATH)
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
ZC_ENV = {"ZELLIJ_CLAUDE_STATE": STATE, "ZELLIJ_CLAUDE_CONFIG": os.path.join(WORK, "config.ini"),
          "ZELLIJ_CLAUDE_ONLY": SESSION, "ZELLIJ_CLAUDE_BIN": ZC, "ZELLIJ_CLAUDE_QUIET": "3",
          "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
          "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
E = "\x1b["


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, env=GIT_ENV, capture_output=True, text=True, check=True).stdout.strip()


def write(path, text, executable=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def commit(repo, name, text, message):
    write(os.path.join(repo, name), text)
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-q", "-m", message)


# ---------------------------------------------------------------- two repositories behind a stand-in for ssh
REMOTES = os.path.join(WORK, "remotes")
write(os.path.join(WORK, "fake-ssh"), '#!/bin/sh\ncd "%s" || exit 1\nfor last; do :; done\neval "$last"\n' % REMOTES,
      executable=True)


def repository(name, branch):
    sh(WORK, "git", "init", "-q", "--bare", "-b", "main", os.path.join(REMOTES, "acme", name + ".git"))
    url, ssh = "git@github.example:acme/%s.git" % name, os.path.join(WORK, "fake-ssh")
    clones = []
    for where in (os.path.join(WORK, "seed-" + name), os.path.join(WORK, "code", name)):
        os.makedirs(os.path.dirname(where), exist_ok=True)
        subprocess.run(["git", "-c", "core.sshCommand=" + ssh, "clone", "-q", url, where], env=GIT_ENV,
                       check=True, capture_output=True)
        sh(where, "git", "config", "core.sshCommand", ssh)
        if not clones:
            commit(where, "main.go", "package main\n\nfunc main() {}\n", "first")
            sh(where, "git", "push", "-q", "origin", "HEAD:main")
        clones.append(where)
    seed, mine = clones
    sh(mine, "git", "remote", "set-head", "origin", "main")
    sh(mine, "git", "checkout", "-q", "-b", branch)
    return seed, mine


seed_api, api = repository("api", "feat/refunds")
commit(api, "refunds.go", "package main\n\n// refunds\n", "refunds: validate amounts")
commit(api, "refunds_test.go", "package main\n", "refunds: tests")
sh(api, "git", "push", "-q", "-u", "origin", "feat/refunds")
commit(api, "invoice.go", "package main\n", "invoice: split the handler")
write(os.path.join(api, "refunds.go"), "package main\n\n// refunds, edited\n")
write(os.path.join(api, "notes.md"), "todo\n")
for i in range(3):  # main moves on: the branch is three behind
    commit(seed_api, "main%d.go" % i, "package main\n", "main: change %d" % i)
sh(seed_api, "git", "push", "-q", "origin", "HEAD:main")

seed_web, web = repository("web", "fix/header")
commit(web, "main.go", "package main\n\nfunc main() { /* mine */ }\n", "header: my change")
commit(seed_web, "main.go", "package main\n\nfunc main() { /* theirs */ }\n", "header: their change")
sh(seed_web, "git", "push", "-q", "origin", "HEAD:main")

write(os.path.join(WORK, "fake-cli"), '#!/bin/sh\ncase "$*" in *feat/refunds*) cat "%s/pr.json";; *) echo "[]";; esac\n' % WORK,
      executable=True)
write(os.path.join(WORK, "pr.json"), json.dumps([
    {"number": 128, "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "BEHIND",
     "url": "https://github.example/acme/api/pull/128", "title": "Refunds", "baseRefName": "main", "headRefOid": "x",
     "reviewDecision": "APPROVED", "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}],
     "updatedAt": "2026-01-01T00:00:00Z"}]))
write(ZC_ENV["ZELLIJ_CLAUDE_CONFIG"], "[ui]\nicons = nerd\n[git]\nupdate = off\nfetch_every = 10\npr_every = 10\n"
      "[remotes]\n* = pr=%s\n" % os.path.join(WORK, "fake-cli"))

# ---------------------------------------------------------------- what the panes show
DIM, B, R = E + "2m", E + "1m", E + "0m"
ORANGE, GREEN, BLUE, MAUVE = E + "38;5;215m", E + "38;5;114m", E + "38;5;111m", E + "38;5;183m"
left = "\n".join([
    "", " %s✳ Claude Code%s  %sclaude --resume 3e5891ce …%s" % (ORANGE, R, DIM, R), "",
    " %s>%s split the invoice handler into three" % (DIM, R), "",
    " %s●%s The refunds path first: it has the fewest callers." % (GREEN, R), "",
    " %s●%s %sUpdate%s(refunds.go)" % (GREEN, R, B, R),
    "   %s⎿  Updated refunds.go with 24 additions and 3 removals%s" % (DIM, R), "",
    " %s●%s %sBash%s(go test ./...)" % (GREEN, R, B, R),
    "   %s⎿  ok   acme/api/billing   0.412s%s" % (DIM, R),
    "   %s   ok   acme/api/refunds   0.198s%s" % (DIM, R), "",
    " %s●%s Two handlers are done and tested. The branch is three commits" % (GREEN, R),
    "   behind main and comes in cleanly; the invoice path is next.", "",
    " %s%s%s" % (DIM, "─" * 70, R), " %s>%s " % (DIM, R), ""])
right = "\n".join([
    "", " %s~/code/api%s %sfeat/refunds%s" % (BLUE, R, MAUVE, R),
    " %s❯%s git log --oneline -3" % (GREEN, R),
    " %sa1f3c9e%s invoice: split the handler" % (ORANGE, R),
    " %s7d20b4a%s refunds: tests" % (ORANGE, R),
    " %s52c8e11%s refunds: validate amounts" % (ORANGE, R), "",
    " %s~/code/api%s %sfeat/refunds%s" % (BLUE, R, MAUVE, R), " %s❯%s " % (GREEN, R), ""])
write(os.path.join(WORK, "left.txt"), left)
write(os.path.join(WORK, "right.txt"), right)
show = "cat %s; exec sleep 100000"
layout = os.path.join(WORK, "scene.kdl")
write(layout, '''layout {
    default_tab_template {
        pane size=1 borderless=true { plugin location="tab-bar"; }
        children
        pane size=1 borderless=true { plugin location="status-bar"; }
    }
    tab name="api" focus=true {
        pane split_direction="vertical" {
            pane name="✳ Split the invoice handler" cwd="%(api)s" command="sh" size="60%%" focus=true { args "-c" "%(left)s"; }
            pane name="api" cwd="%(api)s" command="sh" { args "-c" "%(right)s"; }
        }
    }
    tab name="web" { pane cwd="%(web)s" command="sh" { args "-c" "exec sleep 100000"; }; }
    tab name="docs" { pane cwd="%(work)s" command="sh" { args "-c" "exec sleep 100000"; }; }
}
''' % {"api": api, "web": web, "work": WORK, "left": show % os.path.join(WORK, "left.txt"),
       "right": show % os.path.join(WORK, "right.txt")})


def zellij_config():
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


def stop_watcher():
    try:
        pid = int(open(os.path.join(STATE, "watch.lock")).read().split()[0])
        what = subprocess.run(["ps", "-p", str(pid), "-o", "args="], capture_output=True, text=True).stdout
        if ZC in what and what.rstrip().endswith("watch"):
            os.kill(pid, 15)
    except (OSError, ValueError, IndexError):
        pass


def scene(cols, rows):
    """The session at a size, with the left pane known as a Claude session."""
    c = Client(CONFIG, NAME, cols=cols, rows=rows, env=ZC_ENV, layout=layout, cwd=WORK)
    c.pump(6)
    sid = "3e5891ce-0000-4000-8000-000000000128"
    born = load_zc().server_id(NAME)
    write(os.path.join(STATE, "sessions", NAME, "0-%d.json" % born), json.dumps({
        "server_pid": 0, "server_start": time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(born)),
        "name": NAME, "at": time.time(),
        "panes": {"0": {"session_id": sid, "cwd": api, "pid": 0, "args": "claude"}}}))

    def wait_for(text, where, secs=40):
        end = time.time() + secs
        while time.time() < end:
            c.pump(0.5)
            if text in where():
                return True
        print("  (never saw %r)" % text)
        return False

    def shot(name, first=0, last=None, left=0, right=None):
        path = os.path.join(opt.out, name)
        c.png(path, first, last, font=opt.font, left=left, right=right)
        print("wrote", os.path.relpath(path))

    wait_for("#128", lambda: c.row(-1))
    wait_for("3 behind main", lambda: c.row(-1))
    c.pump(3)
    return c, shot, wait_for


CONFIG = zellij_config()
os.makedirs(opt.out, exist_ok=True)

# the whole window, and the menu
c, shot, wait_for = scene(150, 34)
try:
    shot("hero.png")
    c.key(b"\x1bg", 0.5)
    wait_for("Auto-update", lambda: "\n".join(c.rows()), 15)
    c.pump(1.5)
    shot("menu.png", 5, 29, 33, 117)
finally:
    c.close()
time.sleep(2)

# the bars of a wide terminal, in readable pieces
WIDE, ROWS = 236, 12
c, shot, wait_for = scene(WIDE, ROWS)
try:
    wait_for("memory on", lambda: c.row(-1))
    c.pump(2)
    shot("status-left.png", ROWS - 1, ROWS, 0, 80)
    shot("status-right.png", ROWS - 1, ROWS, WIDE - 152, WIDE)
    shot("tabs.png", 0, 1, 0, 60)
    c.key(b"\x10", 1.0)
    shot("status-pane.png", ROWS - 1, ROWS, 0, 128)
    c.key(b"\x1b", 0.6)
    c.key(b"\x14", 1.0)
    shot("status-tab.png", ROWS - 1, ROWS, 0, 128)
    c.key(b"\x1b", 0.6)
    c.key(b"\x07", 1.0)
    shot("status-locked.png", ROWS - 1, ROWS, WIDE - 152, WIDE)
    c.key(b"\x07", 0.6)
    c.action("go-to-tab", "2")
    wait_for("conflicts with main", lambda: c.row(-1))
    c.pump(1)
    shot("status-conflict.png", ROWS - 1, ROWS, 0, 80)
finally:
    c.close()
    stop_watcher()
