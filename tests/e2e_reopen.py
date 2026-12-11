#!/usr/bin/env python3
"""Reopen test: drives a real zellij client in a pty in a throwaway session and checks that
  - the status bar shows the reopen shortcuts (normal mode and pane mode),
  - closed panes and tabs are remembered (with their directory and layout),
  - Ctrl p u, Ctrl t u and Alt u bring them back, the helper plugin never shows up on screen.

usage: tests/e2e_reopen.py [--config CONFIG.kdl]   (a config with the zellij-claude snippet)
"""
import argparse, fcntl, importlib.machinery, importlib.util, json, os, pty, re, resource, select
import struct, subprocess, sys, tempfile, termios, time

HERE = os.path.dirname(os.path.abspath(__file__))
ZC = os.path.join(HERE, "..", "bin", "zellij-claude")
ap = argparse.ArgumentParser()
ap.add_argument("--config", default=os.path.expanduser("~/.config/zellij/config.kdl"))
ap.add_argument("--session", default="zc-reopen-test")
opt = ap.parse_args()
CFG, NAME = os.path.abspath(opt.config), opt.session
WORK = tempfile.mkdtemp(prefix="zc-reopen-")
loader = importlib.machinery.SourceFileLoader("zc", ZC)
spec = importlib.util.spec_from_loader("zc", loader)
zc = importlib.util.module_from_spec(spec)
loader.exec_module(zc)

env = {k: v for k, v in os.environ.items() if not k.startswith("ZELLIJ")}
env["TERM"] = "xterm-256color"
out = bytearray()
results = []


def check(label, ok, detail=""):
    results.append((label, bool(ok)))
    print(("PASS " if ok else "FAIL ") + label + ((" -- " + str(detail)) if detail and not ok else ""), flush=True)


def spawn():
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(os.path.expanduser("~"))
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (10240, hard))
        os.execvpe("zellij", ["zellij", "--config", CFG, "attach", "-c", NAME], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 200, 0, 0))
    return pid, fd


def pump(fd, secs):
    end = time.time() + secs
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                out.extend(os.read(fd, 65536))
            except OSError:
                return


def screen_text(since):
    s = out[since:].decode("utf-8", "replace")
    s = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", s)
    s = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", s)
    return s


def za(*a):
    return subprocess.run(["zellij", "-s", NAME, "action"] + list(a), capture_output=True, text=True, env=env)


def view():
    for _ in range(20):
        v = zc.view_of(*zc.read_view(NAME))
        if v:
            return v
        time.sleep(0.2)


def shape():
    v = view()
    return [(t["name"], len(t["ids"])) for t in v["tabs"]]


def closed():
    return zc.read_json(zc.closed_path(NAME)) or []


def key(fd, data, wait=0.3):
    os.write(fd, data)
    pump(fd, wait)


pid, fd = spawn()
pump(fd, 8)
mark = 0
txt = screen_text(0)
check("normal-mode bar shows Alt ... u reopen", "u reopen" in txt.lower() and "Alt" in txt, txt[-600:])
mark = len(out)
key(fd, b"\x10", 1.0)  # Ctrl p
txt = screen_text(mark)
check("pane-mode bar shows u reopen", "u reopen" in txt.lower(), txt[-800:])
key(fd, b"\x1b", 0.8)  # Esc back to normal
meta = open(os.path.join(zc.info_root(), NAME, "session-metadata.kdl")).read()
blocks = [b for b in meta.split("    pane {") if 'plugin_url "zc-helper"' in b]
check("no helper pane on screen", all("is_suppressed true" in b for b in blocks), blocks)
pump(fd, 2)

# pane: close it, reopen with Ctrl p u
za("new-pane", "--cwd", "/usr/share")
pump(fd, 2.5)
before = shape()
za("close-pane")
pump(fd, 2.5)
c = closed()
check("closed pane recorded", c and c[-1]["kind"] == "pane", c[-1:] if c else c)
key(fd, b"\x10", 0.4)
key(fd, b"u", 3.0)
check("Ctrl p u reopened the pane", shape() == before and not closed(), (before, shape(), closed()))

# tab: two panes, close it, reopen with Ctrl t u
open(os.path.join(WORK, "t2.kdl"), "w").write(
    'layout {\n pane size=1 borderless=true { plugin location="tab-bar"; }\n'
    ' pane split_direction="vertical" { pane cwd="/usr/share"; pane cwd="/usr/lib"; }\n'
    ' pane size=1 borderless=true { plugin location="status-bar"; }\n}\n')
za("new-tab", "--name", "t2", "--layout", os.path.join(WORK, "t2.kdl"))
pump(fd, 2.5)
before = shape()
za("close-tab")
pump(fd, 2.5)
c = closed()
check("closed tab recorded with its 2 panes", c and c[-1]["kind"] == "tab" and c[-1]["panes"] == 2, c[-1:] if c else c)
key(fd, b"\x14", 0.4)
key(fd, b"u", 4.0)
check("Ctrl t u reopened the tab in place", shape() == before and not closed(), (before, shape(), closed()))
lay = za("dump-layout").stdout
check("reopened tab keeps the split and cwd", re.search(r'tab name="t2"[\s\S]*split_direction="vertical"[\s\S]*cwd="/usr/lib"', lay) is not None)

# Alt u: whatever was closed last
za("new-pane", "--cwd", "/usr/bin")
pump(fd, 2.5)
before = shape()
za("close-pane")
pump(fd, 2.5)
key(fd, b"\x1bu", 3.0)
check("Alt u reopened the last closed thing", shape() == before and not closed(), (before, shape(), closed()))

# a tab's only pane closed counts as a pane for Ctrl p u
za("new-tab", "--name", "solo")
pump(fd, 2.5)
before = shape()
za("close-pane")
pump(fd, 2.5)
key(fd, b"\x10", 0.4)
key(fd, b"u", 4.0)
check("closing a tab's last pane, Ctrl p u brings the tab back", shape() == before, (before, shape()))

meta = open(os.path.join(zc.info_root(), NAME, "session-metadata.kdl")).read()
blocks = [b for b in meta.split("    pane {") if 'plugin_url "zc-helper"' in b]
check("after the keys still no visible helper pane", all("is_suppressed true" in b for b in blocks), blocks)
print("helper instances in metadata:", len(blocks))
# a closed shell pane comes back in its directory (zellij ignores --cwd for shells; we cd it)
za("go-to-tab-name", "t2"); pump(fd, 1)
za("move-focus", "right"); pump(fd, 0.5)
za("close-pane"); pump(fd, 2.5)
c = closed()
check("closed shell pane remembered its directory", c and c[-1]["cwd"] == "/usr/lib", c[-1:])
key(fd, b"\x10", 0.4); key(fd, b"u", 4.0)
import subprocess as sp
srvs = [l.split()[0] for l in sp.run(["ps","-axo","pid,command"],capture_output=True,text=True).stdout.splitlines() if l.rstrip().endswith("/" + NAME) and "--server" in l]
cwds = []
for l in sp.run(["ps","-axo","pid,ppid,command"],capture_output=True,text=True).stdout.splitlines():
    f = l.split()
    if len(f) > 2 and srvs and f[1] == srvs[0]:
        cwds += [x[1:] for x in sp.run(["lsof","-a","-p",f[0],"-d","cwd","-Fn"],capture_output=True,text=True).stdout.split("\n") if x.startswith("n")]
check("reopened shell is in /usr/lib", "/usr/lib" in cwds, cwds)
print(json.dumps(shape()))
os.kill(pid, 9)
for cmd in ("kill-session", "delete-session"):
    subprocess.run(["zellij", cmd, NAME], capture_output=True, env=env)
for p in (zc.closed_path(NAME),):
    if os.path.exists(p):
        os.remove(p)
print("SUMMARY %d/%d passed" % (sum(ok for _, ok in results), len(results)))
sys.exit(0 if all(ok for _, ok in results) else 1)
