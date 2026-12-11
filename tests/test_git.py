#!/usr/bin/env python3
"""Git, pull request and memory logic against throwaway repositories. No zellij, no network:
"origin" is a bare repository in a temp directory and the GitHub CLI is a script that prints
canned JSON.

usage: tests/test_git.py
"""
import json, os, stat, subprocess, sys, tempfile, time

WORK = tempfile.mkdtemp(prefix="zc-git-")
os.environ["ZELLIJ_CLAUDE_STATE"] = os.path.join(WORK, "state")
os.environ["ZELLIJ_CLAUDE_CONFIG"] = os.path.join(WORK, "config.ini")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import load_zc  # noqa: E402

zc = load_zc()
results = []
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
zc.GIT_ENV.update({k: ENV[k] for k in ENV if k.startswith("GIT_")})


def check(label, ok, detail=""):
    results.append((label, bool(ok)))
    print(("PASS " if ok else "FAIL ") + label + ((" -- " + str(detail)) if detail and not ok else ""), flush=True)


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def commit(repo, name, text, message):
    write(os.path.join(repo, name), text)
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-q", "-m", message)


def fresh(name):
    """A clone of a new bare origin with one commit on main; a second clone stands in for a colleague."""
    origin = os.path.join(WORK, name + "-origin.git")
    sh(WORK, "git", "init", "-q", "--bare", "-b", "main", origin)
    seed = os.path.join(WORK, name + "-seed")
    sh(WORK, "git", "clone", "-q", origin, seed)
    commit(seed, "a.txt", "one\ntwo\nthree\n", "first")
    sh(seed, "git", "push", "-q", "origin", "HEAD:main")
    mine = os.path.join(WORK, name)
    sh(WORK, "git", "clone", "-q", origin, mine)
    return os.path.realpath(mine), seed


def main_moves(seed, name="b.txt", text="from main\n"):
    sh(seed, "git", "pull", "-q", "origin", "main")
    commit(seed, name, text, "main moves: " + name)
    sh(seed, "git", "push", "-q", "origin", "HEAD:main")


def look(repo, fetch=True):
    info = zc.tree_now(repo)
    if fetch:
        zc.git_fetch(info)
        info = zc.tree_now(repo)
    return info


# ---------------------------------------------------------------- remotes and rules
check("remote: ssh alias", zc.parse_remote("git@github.com-personal:Eric-Jalal/zellij-claude.git")
      == ("github.com-personal", "Eric-Jalal/zellij-claude"))
check("remote: https", zc.parse_remote("https://github.com/zellij-org/zellij") == ("github.com", "zellij-org/zellij"))
check("remote: ssh url with port", zc.parse_remote("ssh://git@git.example.com:2222/team/app.git")
      == ("git.example.com", "team/app"))
check("remote: a local path is no remote", zc.parse_remote("/srv/git/app.git") is None)
write(os.environ["ZELLIJ_CLAUDE_CONFIG"], "[git]\nupdate = auto\n[remotes]\n"
      "github.com-work/* = pr=work-cli update=off\ngithub.com/me/* = pr=off\n* = fetch=off\n")
r = zc.remote_rule("github.com-work/acme/app")
check("rule: first match wins, per identity", r == {"pr": "work-cli", "fetch": True, "update": "off"}, r)
r = zc.remote_rule("github.com/me/notes")
check("rule: pull requests off for a remote", r["pr"] is None and r["update"] == "auto", r)
r = zc.remote_rule("gitlab.com/x/y")
check("rule: catch-all", r["fetch"] is False and r["pr"] == "gh", r)
os.remove(os.environ["ZELLIJ_CLAUDE_CONFIG"])
zc._CONF["data"] = None
check("rule: defaults without a config file", zc.remote_rule("github.com/a/b") == {"pr": "gh", "fetch": True, "update": "off"})

# ---------------------------------------------------------------- status
repo, seed = fresh("status")
info = look(repo)
check("status: clean default branch", info["branch"] == "main" and info["is_default"] and info["base"] == "origin/main"
      and not (info["staged"] or info["changed"] or info["untracked"]), info)
sh(repo, "git", "checkout", "-q", "-b", "feat/x")
commit(repo, "c.txt", "mine\n", "mine")
write(os.path.join(repo, "a.txt"), "one\nTWO\nthree\n")
write(os.path.join(repo, "new.txt"), "x\n")
write(os.path.join(repo, "staged.txt"), "x\n")
sh(repo, "git", "add", "staged.txt")
info = look(repo)
check("status: branch, counts", (info["branch"], info["staged"], info["changed"], info["untracked"], info["ahead"],
                                 info["behind"]) == ("feat/x", 1, 1, 1, 1, 0), info)
check("status: no upstream yet", info["upstream"] is None and not info["is_default"])
how, why = zc.update_plan(info, "auto")
check("plan: up to date", how is None and "up to date" in why, why)

# ---------------------------------------------------------------- update: rebase, merge, fast-forward
main_moves(seed)
info = look(repo)
check("standing: behind after main moved", info["behind"] == 1 and info["merge"] == "clean", info)
how, why = zc.update_plan(info, "auto")
check("plan: never with uncommitted changes", how is None and why == "uncommitted changes", why)
sh(repo, "git", "stash", "-q", "--include-untracked")
info = look(repo)
how, why = zc.update_plan(info, "auto")
check("plan: an unpushed branch is rebased", how == "rebase", (how, why))
before = info["oid"]
done, text = zc.run_update(info, how)
info = look(repo)
check("update: rebased onto main", done and info["behind"] == 0 and info["ahead"] == 1 and "rebased" in text, text)
check("update: the old tip is kept", sh(repo, "git", "rev-parse", "refs/zellij-claude/backup/feat/x") == before)
check("update: no merge commit after a rebase", sh(repo, "git", "rev-list", "--merges", "--count", "HEAD") == "0")
done, text = zc.undo_update(repo)
check("undo: back at the old tip", done and sh(repo, "git", "rev-parse", "HEAD") == before, text)
done, text = zc.undo_update(repo)
check("undo: only once", not done, text)

sh(repo, "git", "push", "-q", "-u", "origin", "feat/x")
info = look(repo)
how, why = zc.update_plan(info, "auto")
check("plan: a pushed branch is merged, not rebased", how == "merge" and info["upstream"] == "origin/feat/x", (how, why))
check("plan: rebase when the user says so", zc.update_plan(info, "rebase")[0] == "rebase")
done, text = zc.run_update(info, how)
info = look(repo)
check("update: merged main in", done and info["behind"] == 0 and sh(repo, "git", "rev-list", "--merges", "--count", "HEAD") == "1", text)
check("update: the merge commit says what it is", "Merge origin/main into feat/x" in sh(repo, "git", "log", "-1", "--format=%s"))
check("update: the published commits were not rewritten", sh(repo, "git", "merge-base", "--is-ancestor", "origin/feat/x", "HEAD") == "")

sh(repo, "git", "checkout", "-q", "main")
info = look(repo)
how, why = zc.update_plan(info, "auto")
check("plan: the default branch is fast-forwarded", how == "ff" and info["is_default"], (how, why, info["behind"]))
done, text = zc.run_update(info, how)
check("update: fast-forward", done and "fast-forwarded" in text and look(repo)["behind"] == 0, text)
commit(repo, "local.txt", "x\n", "local commit on main")
main_moves(seed, "d.txt")
info = look(repo)
how, why = zc.update_plan(info, "auto")
check("plan: a default branch with local commits is left alone", how is None and "local commits" in why, (how, why))

# ---------------------------------------------------------------- conflicts
repo, seed = fresh("conflict")
sh(repo, "git", "checkout", "-q", "-b", "feat/clash")
commit(repo, "a.txt", "one\nMINE\nthree\n", "my change")
main_moves(seed, "a.txt", "one\nTHEIRS\nthree\n")
info = look(repo)
check("conflict: seen before anything is touched", info["merge"] == "conflict" and info["files"] == ["a.txt"], info)
how, why = zc.update_plan(info, "auto")
check("plan: a conflict is never updated", how is None and why == "conflicts with main", why)
check("warning: the tree needs the user", zc.tree_warning(info) == "conflicts with main")
spans = [s["t"] for s in zc.tree_spans(info, True)]
check("bar: the conflict is spelled out", any("conflicts with main" in t for t in spans), spans)
# forced (as if the check had been wrong): the attempt is aborted and the branch is as before
tip = info["oid"]
done, text = zc.run_update(info, "rebase")
left = zc.git_status(repo, info["gitdir"])
check("update: a failed rebase is aborted", not done and left["oid"] == tip and left["op"] is None and "as it was" in text, text)
done, text = zc.run_update(info, "merge")
left = zc.git_status(repo, info["gitdir"])
check("update: a failed merge is aborted", not done and left["oid"] == tip and left["op"] is None and not left["conflicted"], text)
subprocess.run(["git", "merge", "origin/main"], cwd=repo, env=ENV, capture_output=True)
info = look(repo, fetch=False)
check("status: a merge left in progress is seen", info["op"] == "merge" and info["conflicted"] == 1, info)
check("plan: nothing during an operation", zc.update_plan(info, "auto") == (None, "a merge is in progress"))
sh(repo, "git", "merge", "--abort")

# ---------------------------------------------------------------- work in the tree is never touched
repo, seed = fresh("guard")
sh(repo, "git", "checkout", "-q", "-b", "feat/guard")
commit(repo, "g.txt", "x\n", "mine")
main_moves(seed)
info = look(repo)
write(os.path.join(repo, "g.txt"), "edited after the check\n")
done, text = zc.run_update(info, "rebase")
check("update: refuses when the tree changed after the check", not done and "changed meanwhile" in text, text)
check("update: the edit is still there", open(os.path.join(repo, "g.txt")).read() == "edited after the check\n")

# ---------------------------------------------------------------- pull requests through a fake CLI
cli = os.path.join(WORK, "fake-cli")
answer = os.path.join(WORK, "answer.json")
write(cli, "#!/bin/sh\necho \"$@\" > %s/args\ncat %s\n" % (WORK, answer))
os.chmod(cli, os.stat(cli).st_mode | stat.S_IXUSR)
write(answer, json.dumps([
    {"number": 7, "state": "MERGED", "isDraft": False, "mergeable": "UNKNOWN", "mergeStateStatus": "UNKNOWN",
     "url": "https://github.com/acme/app/pull/7", "title": "old", "baseRefName": "main", "headRefOid": "aaa",
     "reviewDecision": "", "statusCheckRollup": [], "updatedAt": "2026-01-01T00:00:00Z"},
    {"number": 12, "state": "OPEN", "isDraft": False, "mergeable": "CONFLICTING", "mergeStateStatus": "DIRTY",
     "url": "https://github.com/acme/app/pull/12", "title": "new", "baseRefName": "main", "headRefOid": "bbb",
     "reviewDecision": "APPROVED", "updatedAt": "2025-12-01T00:00:00Z",
     "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}, {"state": "PENDING"}]}]))
pr, error = zc.find_pr(cli, "github.com", "acme/app", "feat/x")
args = open(os.path.join(WORK, "args")).read()
check("pr: asks for the branch in the repository", "--repo acme/app" in args and "--head feat/x" in args, args)
check("pr: the open one wins over a newer merged one", error is None and pr["number"] == 12 and pr["state"] == "open", pr)
check("pr: conflict, review and checks are read", (pr["mergeable"], pr["review"], pr["checks"]) == ("conflict", "approved", "pending"), pr)
pr2, _ = zc.find_pr(cli, "git.example.com", "team/app", "b")
check("pr: another host is named", "--repo git.example.com/team/app" in open(os.path.join(WORK, "args")).read())
write(answer, "[]")
check("pr: none", zc.find_pr(cli, "github.com", "acme/app", "x") == ({}, None))
check("pr: a missing CLI is an error, not a crash", zc.find_pr(os.path.join(WORK, "nope"), "github.com", "a/b", "x")[0] is None)
check("checks: fail beats pending", zc.checks_of([{"state": "PENDING"}, {"status": "COMPLETED", "conclusion": "FAILURE"}]) == "fail")
check("checks: all green", zc.checks_of([{"status": "COMPLETED", "conclusion": "SUCCESS"}, {"state": "SUCCESS"}]) == "pass")
info = look(repo, fetch=False)
info["pr"] = pr
check("warning: a conflicting pull request", zc.tree_warning(dict(info, merge="clean")) == "the pull request has conflicts")
spans = [s["t"] for s in zc.tree_spans(dict(info, merge="clean", changed=0), False)]
check("bar: pull request number and its conflict", any("#12" in t for t in spans) and any("PR conflicts" in t for t in spans), spans)

# ---------------------------------------------------------------- Claude's memory
sid = "11111111-2222-3333-4444-555555555555"
mem = os.path.expanduser("~/.claude/projects/-tmp-x/memory/MEMORY.md")


def tool(name, **inp):
    return {"session_id": sid, "tool_name": name, "tool_input": inp}


check("memory: on by default, nothing is refused", zc.memory_verdict(tool("Write", file_path=mem)) is None
      and not os.path.exists(zc.RESTRICTED))
zc.set_memory_pref(sid, on=False)
check("memory off: the marker for the hook's fast path", os.path.exists(zc.RESTRICTED))
check("memory off: writing a memory file is refused", "switched off" in (zc.memory_verdict(tool("Write", file_path=mem)) or ""))
check("memory off: reading one too", zc.memory_verdict(tool("Read", file_path=mem)) is not None)
check("memory off: also through the shell", zc.memory_verdict(tool("Bash", command="cat %s" % mem)) is not None)
check("memory off: other files are untouched", zc.memory_verdict(tool("Write", file_path="/tmp/x/main.go")) is None
      and zc.memory_verdict(tool("Bash", command="ls /tmp")) is None)
check("memory off: a memory server's tools are refused", zc.memory_verdict(tool("mcp__memory__create_entities")) is not None
      and zc.memory_verdict(tool("mcp__github__list_issues")) is None)
check("memory off: another session is not affected", zc.memory_verdict(dict(tool("Write", file_path=mem), session_id="other")) is None)
check("memory off: the session is told at its start", "switched off" in zc.memory_context(sid))
args = zc.memory_args(["--model", "x"], sid)
check("memory off: a resume starts Claude Code without its memory", args[-2:] == ["--settings", zc.MEM_OFF_SETTINGS]
      and json.load(open(zc.MEM_OFF_SETTINGS)) == {"autoMemoryEnabled": False}, args)
zc.set_memory_pref(sid, on=True, provider="mcp:graph")
check("memory elsewhere: the files are closed, the chosen server is open",
      "graph" in (zc.memory_verdict(tool("Edit", file_path=mem)) or "") and zc.memory_verdict(tool("mcp__graph__add")) is None)
zc.set_memory_pref(sid, provider=zc.BUILT_IN)
check("memory on again: nothing refused, marker gone, plain resume", zc.memory_verdict(tool("Write", file_path=mem)) is None
      and not os.path.exists(zc.RESTRICTED) and zc.memory_args(args, sid) == ["--model", "x"])

# memory to a git remote: the directory as its own repository
mdir = os.path.join(WORK, "memory")
remote = os.path.join(WORK, "memory-remote.git")
sh(WORK, "git", "init", "-q", "--bare", "-b", "main", remote)
write(os.path.join(mdir, "MEMORY.md"), "- one\n")
check("memory sync: nothing without a remote", zc.sync_memory(mdir)[0] is False)
done, text = zc.memory_remote(mdir, remote)
check("memory remote: first push", done and sh(remote, "git", "log", "--format=%s", "-1").startswith("memory:"), text)
check("memory sync: nothing new, nothing sent", zc.sync_memory(mdir) == (True, "nothing new"))
time.sleep(1.1)
write(os.path.join(mdir, "topic.md"), "x\n")
done, text = zc.sync_memory(mdir)
check("memory sync: a change is pushed", done and "topic.md" in sh(remote, "git", "ls-tree", "--name-only", "main"), text)

# notes for Claude
zc.add_note(sid, "first")
zc.add_note(sid, "second")
check("notes: delivered once", zc.take_notes(sid) == ["first", "second"] and zc.take_notes(sid) == [])

print("SUMMARY %d/%d passed" % (sum(ok for _, ok in results), len(results)))
sys.exit(0 if all(ok for _, ok in results) else 1)
