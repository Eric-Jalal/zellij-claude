#!/usr/bin/env python3
"""Grant (or take back) what zellij-claude's plugins may do, in zellij's permissions.kdl.

    permissions.py add DIR      DIR holds status-bar.wasm, tab-bar.wasm and zc-helper.wasm
    permissions.py remove DIR

zellij asks for a plugin's permissions in the plugin's own pane; a one-line bar has little room
for the question and a hidden helper has no pane at all, so the answers are written ahead. The
table of permissions and the writing live in bin/zellij-claude (`grant_permissions`), because the
watcher keeps the entries in place too.
"""
import importlib.machinery, importlib.util, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("zc", os.path.join(HERE, "..", "bin", "zellij-claude"))
spec = importlib.util.spec_from_loader("zc", loader)
zc = importlib.util.module_from_spec(spec)
loader.exec_module(zc)

if len(sys.argv) != 3 or sys.argv[1] not in ("add", "remove"):
    sys.exit(__doc__)
zc.grant_permissions(os.path.abspath(sys.argv[2]), remove=sys.argv[1] == "remove")
