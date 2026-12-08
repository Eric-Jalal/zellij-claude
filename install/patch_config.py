#!/usr/bin/env python3
"""Add (or remove) zellij-claude's part of a zellij config.kdl.

    patch_config.py CONFIG --plugins DIR        add: reopen keys, status bar, helper, options
    patch_config.py CONFIG --remove             take it all out again, restoring replaced lines

Everything added sits between `// >>> zellij-claude` and `// <<< zellij-claude`; a line it
replaces is kept inside as `// zellij-claude original: ...` and comes back on --remove. Running
it twice gives the same file. An existing binding of the same key is left alone (with a warning).
"""
import argparse, importlib.machinery, importlib.util, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("zc", os.path.join(HERE, "..", "bin", "zellij-claude"))
spec = importlib.util.spec_from_loader("zc", loader)
zc = importlib.util.module_from_spec(spec)
loader.exec_module(zc)

BEGIN, END, ORIG = "// >>> zellij-claude", "// <<< zellij-claude", "// zellij-claude original: "

OPTIONS = [  # key, value, why
    ("session_serialization", "true", "sessions come back after a crash or a reboot"),
    ("serialization_interval", "1", "save the layout every second (zellij's default is 60)"),
    ("on_force_close", '"detach"', "closing the terminal window only detaches"),
]


def msg(payload, indent):
    i = " " * indent
    return ['%sMessagePlugin "zc-helper" {' % i, '%s    name "zc-reopen"' % i,
            '%s    payload "%s"' % (i, payload), "%s}" % i]


BINDS = [  # (mode node, its arguments, key, lines at 4 spaces, what it does)
    ("pane", [], "u", ['bind "u" {'] + msg("pane", 4) + ['    SwitchToMode "normal"', "}"],
     "reopen the last closed pane"),
    ("tab", [], "u", ['bind "u" {'] + msg("tab", 4) + ['    SwitchToMode "normal"', "}"],
     "reopen the last closed tab"),
    ("shared_except", ["locked"], "Alt u", ['bind "Alt u" {'] + msg("last", 4) + ["}"],
     "reopen whatever was closed last"),
]


def strip(text):
    """Take every marked region out, putting replaced lines back."""
    out, inside, kept = [], False, []
    for line in text.splitlines(True):
        s = line.strip()
        if s == BEGIN:
            inside, kept = True, []
            continue
        if inside:
            if s == END:
                inside = False
                out.extend(kept)
            elif s.startswith(ORIG):
                indent = line[:len(line) - len(line.lstrip())]
                kept.append(indent + s[len(ORIG):] + "\n")
            continue
        out.append(line)
    return "".join(out)


def region(lines, indent, why=None, original=None):
    pad = " " * indent
    body = [pad + BEGIN]
    if why:
        body.append(pad + "// " + why)
    if original is not None:
        body.append(pad + ORIG + original.strip())
    body += [(pad + l) if l else "" for l in lines]
    body.append(pad + END)
    return "\n".join(body) + "\n"


def sep(text):
    """A newline before something appended at the end, only if the file lacks its last one."""
    return "" if not text or text.endswith("\n") else "\n"


def line_start(text, pos):
    return text.rfind("\n", 0, pos) + 1


def line_end(text, pos):
    e = text.find("\n", pos)
    return len(text) if e < 0 else e + 1


def closing_line(text, node):
    """Start of the line holding a block node's closing brace."""
    return line_start(text, node.end - 1)


def child(node, name, args=None):
    for c in node.children:
        if c.name == name and (args is None or [str(a) for a in c.args()] == args):
            return c
    return None


def default_plugins_block():
    out = subprocess.run(["zellij", "setup", "--dump-config"], capture_output=True, text=True).stdout
    m = re.search(r"^plugins \{\n.*?^\}\n", out, re.M | re.S)
    return m.group(0) if m else 'plugins {\n    tab-bar location="zellij:tab-bar"\n    status-bar location="zellij:status-bar"\n}\n'


def patch(text, plugins):
    text = strip(text)
    if text and not text.endswith("\n"):
        text += "\n"
    root = zc.parse(text)
    edits, warnings = [], []
    bar = 'status-bar location="file:%s"' % os.path.join(plugins, "status-bar.wasm")
    helper = 'zc-helper location="file:%s"' % os.path.join(plugins, "zc-helper.wasm")

    kb = child(root, "keybinds")
    if kb is None:
        lines = ["keybinds {"]
        for mode, args, key, bind, why in BINDS:
            head = mode + "".join(' "%s"' % a for a in args)
            lines += ["    %s {" % head, "        // " + why] + ["        " + l for l in bind] + ["    }"]
        lines.append("}")
        edits.append((len(text), len(text), sep(text) + region(lines, 0, "zellij-claude reopen shortcuts")))
    else:
        missing = []
        for mode, args, key, bind, why in BINDS:
            node = child(kb, mode, args)
            if node is None:
                missing.append((mode, args, bind, why))
                continue
            taken = [c for c in node.children if c.name == "bind" and key in [str(a) for a in c.args()]]
            if taken:
                warnings.append('%s mode already binds "%s"; left as it is (zellij-claude would %s)'
                                % (mode, key, why))
                continue
            pos = closing_line(text, node)
            edits.append((pos, pos, region(bind, len(node.indent) + 4, why)))
        if missing:
            lines = []
            for mode, args, bind, why in missing:
                head = mode + "".join(' "%s"' % a for a in args)
                lines += ["%s {" % head] + ["    " + l for l in bind] + ["}"]
            pos = closing_line(text, kb)
            edits.append((pos, pos, region(lines, len(kb.indent) + 4, "zellij-claude reopen shortcuts")))

    pl = child(root, "plugins")
    if pl is None:
        block = default_plugins_block()
        block = re.sub(r"^(\s*)status-bar location=\"[^\"]*\"", lambda m: m.group(1) + bar, block, flags=re.M)
        block = block.replace("plugins {\n", "plugins {\n    %s\n" % helper, 1)
        edits.append((len(text), len(text), sep(text) + region(block.rstrip("\n").split("\n"), 0,
                                                           "plugin aliases, with zellij-claude's status bar")))
    else:
        sb = child(pl, "status-bar")
        if sb is not None:
            s, e = line_start(text, sb.start), line_end(text, sb.end if not sb.block else sb.end)
            edits.append((s, e, region([bar], len(sb.indent), "the status bar that shows the reopen keys",
                                       original=text[s:e])))
            ins = e
        else:
            ins = closing_line(text, pl)
            edits.append((ins, ins, region([bar], len(pl.indent) + 4, "the status bar that shows the reopen keys")))
        if child(pl, "zc-helper") is None:
            edits.append((ins, ins, region([helper], len(pl.indent) + 4, "runs the reopen keys in the background")))

    lp = child(root, "load_plugins")
    instances = []
    for payload in ("pane", "tab", "last"):
        instances += ["zc-helper {", '    name "zc-reopen"', '    payload "%s"' % payload, "}"]
    why = "one background helper per reopen key (its message is part of its configuration)"
    if lp is None:
        edits.append((len(text), len(text), sep(text) + region(["load_plugins {"] + ["    " + l for l in instances] + ["}"], 0, why)))
    else:
        pos = closing_line(text, lp)
        edits.append((pos, pos, region(instances, len(lp.indent) + 4, why)))

    tail = []
    for key, value, why in OPTIONS:
        node = child(root, key)
        if node is not None:
            s, e = line_start(text, node.start), line_end(text, node.end)
            edits.append((s, e, region(["%s %s" % (key, value)], len(node.indent), why, original=text[s:e])))
        else:
            tail += ["// " + why, "%s %s" % (key, value)]
    if tail:
        edits.append((len(text), len(text), sep(text) + region(tail, 0, "zellij-claude: sessions survive crashes and reboots")))

    out = text
    for s, e, new in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        out = out[:s] + new + out[e:]
    if not out.endswith("\n"):
        out += "\n"
    return out, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("config")
    ap.add_argument("--plugins", help="directory holding status-bar.wasm and zc-helper.wasm")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--stdout", action="store_true", help="print instead of writing")
    a = ap.parse_args()
    text = open(a.config).read() if os.path.exists(a.config) else ""
    if a.remove:
        out, warnings = strip(text), []
    else:
        if not a.plugins:
            ap.error("--plugins is required")
        out, warnings = patch(text, os.path.abspath(os.path.expanduser(a.plugins)))
    for w in warnings:
        print("zellij-claude: " + w, file=sys.stderr)
    if a.stdout:
        sys.stdout.write(out)
    elif out != text:
        os.makedirs(os.path.dirname(os.path.abspath(a.config)), exist_ok=True)
        with open(a.config + ".zc-tmp", "w") as f:
            f.write(out)
        os.replace(a.config + ".zc-tmp", a.config)


if __name__ == "__main__":
    main()
