#!/usr/bin/env python3
"""Grant (or take back) what zellij-claude's plugins may do, in zellij's permissions.kdl.

    permissions.py add DIR      DIR holds status-bar.wasm, tab-bar.wasm and zc-helper.wasm
    permissions.py remove DIR

zellij asks for a plugin's permissions in the plugin's own pane; a one-line bar has no room for
the question and a hidden helper has no pane at all, so they are written ahead. zellij keys the
file by the plugin's path.
"""
import os, re, sys

WANT = {"status-bar.wasm": ["ReadApplicationState", "ReadCliPipes"],
        "tab-bar.wasm": ["ReadApplicationState", "ChangeApplicationState", "ReadCliPipes"],
        "zc-helper.wasm": ["RunCommands", "ReadApplicationState"]}


def cache_dir():
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Caches/org.Zellij-Contributors.Zellij")
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "zellij")


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("add", "remove"):
        sys.exit(__doc__)
    mode, plugins = sys.argv[1], sys.argv[2]
    path = os.path.join(cache_dir(), "permissions.kdl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = open(path).read() if os.path.exists(path) else ""
    for name in WANT:  # drop our entries, then write them fresh
        text = re.sub(r'(?ms)^"%s" \{.*?^\}\n?' % re.escape(os.path.join(plugins, name)), "", text)
    if mode == "add":
        text = text.rstrip("\n") + ("\n" if text.strip() else "")
        for name, perms in WANT.items():
            text += '"%s" {\n%s}\n' % (os.path.join(plugins, name), "".join("    %s\n" % p for p in perms))
    with open(path, "w") as f:
        f.write(text)


if __name__ == "__main__":
    main()
