#!/usr/bin/env python3
"""Crash test: a throwaway zellij session's server is killed, then the session comes back
  1. without the layout fix (plain `zellij attach`): the watcher must revive the Claude pane,
  2. through `zellij-claude sync` (the shell wrapper's path): the fix must resume it at once.

A fake `claude` (a script on PATH that logs its arguments and sleeps) stands in for Claude Code,
and the snapshot the Claude hooks would have written is written by the test, right before each
crash. Real sessions are not touched; the server is killed by its own socket path only.

usage: tests/e2e_crash.py [--config CONFIG.kdl]
"""
import argparse, fcntl, importlib.machinery, importlib.util, json, os, pty, select, shutil, signal
import struct, subprocess, sys, tempfile, termios, time

HERE = os.path.dirname(os.path.abspath(__file__))
ZC = os.path.join(HERE, "..", "bin", "zellij-claude")
ap = argparse.ArgumentParser()
ap.add_argument("--config", default=os.path.expanduser("~/.config/zellij/config.kdl"))
ap.add_argument("--session", default="zc-crash-test")
opt = ap.parse_args()
CFG, NAME = os.path.abspath(opt.config), opt.session

loader = importlib.machinery.SourceFileLoader("zc", ZC)
spec = importlib.util.spec_from_loader("zc", loader)
zc = importlib.util.module_from_spec(spec)
loader.exec_module(zc)

WORK = tempfile.mkdtemp(prefix="zc-crash-")
FAKEBIN, FLOG = os.path.join(WORK, "bin"), os.path.join(WORK, "fake-claude.log")
PROJ = os.path.expanduser("~/.claude/projects/-zc-crash-test")
clean = {k: v for k, v in os.environ.items() if not k.startswith("ZELLIJ")}
clean["TERM"] = "xterm-256color"
fake = dict(clean, PATH=FAKEBIN + ":" + clean["PATH"])   # the session's panes find the fake
results, client, fd = [], None, None


def check(label, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + label + ((" -- %s" % (detail,)) if detail and not ok else ""),
          flush=True)


def attach():
    pid, master = pty.fork()
    if pid == 0:
        os.chdir(os.path.expanduser("~"))
        os.execvpe("zellij", ["zellij", "--config", CFG, "attach", "-c", NAME], fake)
    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 200, 0, 0))
    return pid, master


def pump(secs):
    end = time.time() + secs
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                os.read(fd, 65536)
            except OSError:
                time.sleep(0.05)


def za(*a):
    return subprocess.run(["zellij", "-s", NAME, "action"] + list(a), capture_output=True, text=True,
                          env=clean)


def fake_runs():
    out = []
    for line in open(FLOG).read().splitlines():
        head, _, args = line.partition(" :: ")
        pid, sid, pwd = head.split(" ", 2)
        out.append((pid, sid, pwd, args))
    return out


def server():
    """(pid, lstart) of this session's server, found by its socket path."""
    sock = os.path.join(zc.sock_dir(), NAME)
    for pid, p in zc.ps_table().items():
        a = p["args"].split()
        if len(a) >= 3 and a[1] == "--server" and a[2] == sock:
            return pid, p["lstart"]
    return None, None


known = {}   # pane id -> (sid, cwd), for the snapshot written before a crash


def claude_tab(tab, cwd):
    path = os.path.join(WORK, tab + ".kdl")
    with open(path, "w") as f:
        f.write('layout {\n pane size=1 borderless=true { plugin location="tab-bar"; }\n'
                ' pane split_direction="vertical" { pane command="claude" cwd="%s"; pane cwd="/usr/lib"; }\n'
                ' pane size=1 borderless=true { plugin location="status-bar"; }\n}\n' % cwd)
    n = len(fake_runs())
    za("new-tab", "--name", tab, "--layout", path)
    for _ in range(40):
        pump(0.25)
        if len(fake_runs()) > n:
            break
    _, sid, _, _ = fake_runs()[-1]
    with open(os.path.join(PROJ, sid + ".jsonl"), "w") as f:
        f.write(json.dumps({"type": "user", "cwd": cwd}) + "\n")
    pump(2)
    meta = zc.meta_state(open(os.path.join(zc.info_root(), NAME, "session-metadata.kdl")).read())
    pid = [p for p, v in meta["panes"].items() if v["tab_name"] == tab and "claude" in (v["command"] or "")]
    check("the Claude pane of %s is in the metadata" % tab, len(pid) == 1, meta["panes"])
    known[pid[0]] = (sid, cwd)
    pump(12)  # the watcher keeps a consistent copy of the layout every 10 s
    return sid


def write_snapshot():
    """What the Claude hooks + snapshot would have recorded for the running server."""
    spid, lstart = server()
    gen = {"server_pid": spid, "server_start": zc.norm(lstart), "name": NAME, "at": time.time(),
           "panes": {str(p): {"session_id": s, "cwd": c, "pid": 0, "args": "claude"}
                     for p, (s, c) in known.items()}}
    zc.write_json(os.path.join(zc.GENS, NAME, "%d-%d.json" % (spid, zc.epoch(lstart))), gen)


def crash():
    global client
    write_snapshot()
    spid, _ = server()
    os.kill(spid, signal.SIGKILL)
    time.sleep(1)
    os.kill(client, signal.SIGKILL)
    os.waitpid(client, 0)
    time.sleep(1)
    known.clear()


def resumed(sid, secs):
    end = time.time() + secs
    while time.time() < end:
        pump(0.5)
        for _, s, pwd, args in fake_runs():
            if s == sid and "--resume" in args:
                return pwd
    return None


def cleanup():
    if client:
        try:
            os.kill(client, signal.SIGKILL)
        except OSError:
            pass
    subprocess.run(["zellij", "kill-session", NAME], capture_output=True, env=clean)
    subprocess.run(["zellij", "delete-session", NAME], capture_output=True, env=clean)
    for d in (PROJ, os.path.join(zc.COPIES, NAME), os.path.join(zc.GENS, NAME)):
        shutil.rmtree(d, ignore_errors=True)
    for p in [zc.closed_path(NAME)] + [os.path.join(zc.STATE, "retired", f)
                                       for f in os.listdir(os.path.join(zc.STATE, "retired"))
                                       if f.startswith(NAME + "-")]:
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree(WORK, ignore_errors=True)


FAKE = """#!/bin/bash
[[ $1 == --help ]] && exit 0
sid=""; prev=""
for a in "$@"; do [[ $prev == --resume ]] && sid=$a; prev=$a; done
[[ -z $sid ]] && sid=$(uuidgen | tr A-Z a-z)
echo "$$ $sid $PWD :: $*" >> %s
exec /bin/sleep 999999
""" % FLOG

try:
    cleanup()
    os.makedirs(FAKEBIN)
    with open(os.path.join(FAKEBIN, "claude"), "w") as f:
        f.write(FAKE)
    os.chmod(os.path.join(FAKEBIN, "claude"), 0o755)
    open(FLOG, "w").close()
    os.makedirs(PROJ, exist_ok=True)
    subprocess.run([ZC, "ensure-watch"], env=clean)
    client, fd = attach()
    pump(5)

    # 1) the server dies; the session comes back WITHOUT the fix: the watcher revives the pane
    sid1 = claude_tab("cl", "/usr/share")
    crash()
    client, fd = attach()
    pwd = resumed(sid1, 40)
    check("without the fix the watcher revived the Claude pane with --resume", pwd is not None)
    check("the revived pane runs in the conversation's directory", pwd == "/usr/share", pwd)
    names = [n for n in za("query-tab-names").stdout.splitlines() if n]
    check("tab order kept after the revive", names[:2] == ["Tab #1", "cl"], names)

    # 2) the server dies again; the session comes back through sync: the fix resumes at once
    pump(3)
    meta = zc.meta_state(open(os.path.join(zc.info_root(), NAME, "session-metadata.kdl")).read())
    for p, v in meta["panes"].items():
        if v["tab_name"] == "cl" and "claude" in (v["command"] or ""):
            known[p] = (sid1, "/usr/share")
    sid2 = claude_tab("cl2", "/usr/bin")
    crash()
    out = subprocess.run([ZC, "sync"], capture_output=True, text=True, env=clean)
    print("   sync: " + (out.stderr.strip() or "(nothing)"), flush=True)
    client, fd = attach()
    pwd = resumed(sid2, 15)
    check("through sync the Claude pane resumed with --resume at once", pwd == "/usr/bin", pwd)
    lay = open(os.path.join(zc.info_root(), NAME, "session-layout.kdl")).read().split("new_tab_template")[0]
    check("the resurrected layout uses the status bar with the reopen shortcuts",
          "zellij:status-bar" not in lay or not os.path.exists(zc.STATUS_BAR))
finally:
    cleanup()
print("SUMMARY %d/%d passed" % (sum(results), len(results)))
sys.exit(0 if results and all(results) else 1)
