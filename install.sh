#!/bin/sh
# zellij-claude installer. Safe to run again (it updates in place).
#
#   ./install.sh               install or update
#   ./install.sh --link        symlink the scripts instead of copying (for hacking on them)
#   ./install.sh --no-claude   skip the Claude Code hooks
#   ./install.sh --uninstall   take everything out again
#
# Where things go (override with the variables):
#   ZELLIJ_CLAUDE_PREFIX  ~/.local           scripts in $PREFIX/bin, shell file in $PREFIX/share/zellij-claude
#   ZELLIJ_CONFIG_DIR     ~/.config/zellij   plugins in $ZELLIJ_CONFIG_DIR/plugins, config.kdl patched there
set -eu

REPO=$(cd "$(dirname "$0")" && pwd)
PREFIX=${ZELLIJ_CLAUDE_PREFIX:-$HOME/.local}
BIN=$PREFIX/bin
SHARE=$PREFIX/share/zellij-claude
ZDIR=${ZELLIJ_CONFIG_DIR:-$HOME/.config/zellij}
PLUGINS=$ZDIR/plugins
CONFIG=${ZELLIJ_CONFIG_FILE:-$ZDIR/config.kdl}
RELEASE=https://github.com/Eric-Jalal/zellij-claude/releases/latest/download
TESTED=0.42.2

LINK=0 CLAUDE=1 UNINSTALL=0
for arg in "$@"; do
    case $arg in
        --link) LINK=1 ;;
        --no-claude) CLAUDE=0 ;;
        --uninstall) UNINSTALL=1 ;;
        -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m==>\033[0m %s\n' "$*" >&2; }

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
command -v zellij >/dev/null || { echo "zellij is required (https://zellij.dev)" >&2; exit 1; }

case $(uname) in
    Darwin) CACHE=$HOME/Library/Caches/org.Zellij-Contributors.Zellij ;;
    *) CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/zellij ;;
esac
PERMS=$CACHE/permissions.kdl
HOOK="$BIN/zellij-claude hook"
ZSHRC=${ZDOTDIR:-$HOME}/.zshrc
SOURCE_LINE="[ -f \"$SHARE/zellij-claude.zsh\" ] && source \"$SHARE/zellij-claude.zsh\"  # zellij-claude"

# ------------------------------------------------------------------ helpers (python, no deps)

claude_hooks() {  # add|remove
    [ -f "$HOME/.claude/settings.json" ] || [ "$1" = add ] || return 0
    mkdir -p "$HOME/.claude"
    [ -f "$HOME/.claude/settings.json" ] && cp "$HOME/.claude/settings.json" "$HOME/.claude/settings.json.bak-zellij-claude"
    python3 - "$1" "$HOOK" <<'EOF'
import json, pathlib, sys
mode, cmd = sys.argv[1], sys.argv[2]
p = pathlib.Path.home() / ".claude/settings.json"
d = json.loads(p.read_text()) if p.exists() and p.read_text().strip() else {}
hooks = d.setdefault("hooks", {})
for ev in ("SessionStart", "Stop", "SessionEnd"):
    groups = hooks.setdefault(ev, [])
    for g in groups:
        g["hooks"] = [h for h in g.get("hooks", []) if not h.get("command", "").endswith("zellij-claude hook")]
    groups[:] = [g for g in groups if g.get("hooks")]
    if mode == "add":
        groups.append({"hooks": [{"type": "command", "command": cmd, "timeout": 10}]})
    if not groups:
        del hooks[ev]
if not hooks:
    del d["hooks"]
p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
EOF
}

permissions() {  # add|remove
    mkdir -p "$CACHE"
    python3 - "$1" "$PERMS" "$PLUGINS/status-bar.wasm" "$PLUGINS/zc-helper.wasm" <<'EOF'
import os, re, sys
mode, path, bar, helper = sys.argv[1:5]
text = open(path).read() if os.path.exists(path) else ""
want = {bar: ["ReadApplicationState"], helper: ["RunCommands", "ReadApplicationState"]}
for p in want:  # drop our entries, then add them fresh
    text = re.sub(r'(?ms)^"%s" \{.*?^\}\n?' % re.escape(p), "", text)
if mode == "add":
    text = text.rstrip("\n") + ("\n" if text.strip() else "")
    for p, perms in want.items():
        text += '"%s" {\n%s}\n' % (p, "".join("    %s\n" % x for x in perms))
open(path, "w").write(text)
EOF
}

zshrc() {  # add|remove
    touch "$ZSHRC"
    python3 - "$1" "$ZSHRC" "$SOURCE_LINE" <<'EOF'
import re, sys
mode, path, line = sys.argv[1:4]
text = open(path).read()
# an earlier, inline version of the wrapper
text = re.sub(r"\n?# Before attaching, point every Claude pane of a dead.*?\n    command zellij \"\$@\"\n\}\n",
              "\n", text, flags=re.S)
text = "".join(l for l in text.splitlines(True) if not l.rstrip().endswith("# zellij-claude"))
text = text.rstrip("\n") + "\n" if text.strip() else ""
if mode == "add":
    text += "\n" + line + "\n"
open(path, "w").write(text)
EOF
}

install_file() {  # src dest
    mkdir -p "$(dirname "$2")"
    if [ "$LINK" = 1 ]; then ln -sf "$1" "$2"; else cp "$1" "$2.zc-new" && mv "$2.zc-new" "$2"; fi
}

# ------------------------------------------------------------------ uninstall

if [ "$UNINSTALL" = 1 ]; then
    [ -f "$CONFIG" ] && python3 "$REPO/install/patch_config.py" "$CONFIG" --remove && say "config.kdl restored"
    claude_hooks remove && say "Claude Code hooks removed"
    [ -f "$PERMS" ] && permissions remove
    zshrc remove && say "zsh line removed from $ZSHRC"
    [ -x "$BIN/zellij-claude" ] && pkill -f "$BIN/zellij-claude watch" 2>/dev/null || true
    rm -f "$BIN/zellij-claude" "$BIN/claude-resume" "$PLUGINS/status-bar.wasm" "$PLUGINS/zc-helper.wasm"
    rm -rf "$SHARE"
    say "zellij-claude removed (its state stays in ~/.local/state/zellij-claude)"
    exit 0
fi

# ------------------------------------------------------------------ install

ZV=$(zellij --version | awk '{print $NF}')
case $ZV in
    0.42.*) ;;
    *) warn "zellij $ZV: zellij-claude is tested with $TESTED; the status bar plugin is built for 0.42" ;;
esac

install_file "$REPO/bin/zellij-claude" "$BIN/zellij-claude"
install_file "$REPO/bin/claude-resume" "$BIN/claude-resume"
install_file "$REPO/shell/zellij-claude.zsh" "$SHARE/zellij-claude.zsh"
say "scripts in $BIN"

mkdir -p "$PLUGINS"
if command -v cargo >/dev/null && rustup target list --installed 2>/dev/null | grep -q wasm32-wasip1; then
    say "building the plugins (cargo, wasm32-wasip1)"
    (cd "$REPO/plugins" && ZELLIJ_CLAUDE_BIN="$BIN/zellij-claude" cargo build --release --target wasm32-wasip1 --quiet)
    cp "$REPO/plugins/target/wasm32-wasip1/release/status-bar.wasm" "$REPO/plugins/target/wasm32-wasip1/release/zc-helper.wasm" "$PLUGINS/"
else
    say "downloading the prebuilt plugins (no Rust wasm32-wasip1 toolchain here)"
    command -v curl >/dev/null || { echo "curl is required to download the plugins" >&2; exit 1; }
    for p in status-bar zc-helper; do
        if ! curl -fsSL "$RELEASE/$p.wasm" -o "$PLUGINS/$p.wasm.zc-new"; then
            rm -f "$PLUGINS/$p.wasm.zc-new"
            echo "could not download $p.wasm; install Rust and run: rustup target add wasm32-wasip1" >&2
            exit 1
        fi
        mv "$PLUGINS/$p.wasm.zc-new" "$PLUGINS/$p.wasm"
    done
fi
say "plugins in $PLUGINS"

permissions add
say "plugin permissions granted in $PERMS"

if [ -f "$CONFIG" ]; then
    cp "$CONFIG" "$CONFIG.bak-zellij-claude"
else
    mkdir -p "$(dirname "$CONFIG")"
    zellij setup --dump-config > "$CONFIG"
fi
python3 "$REPO/install/patch_config.py" "$CONFIG" --plugins "$PLUGINS"
say "config.kdl patched (backup: $CONFIG.bak-zellij-claude)"

if [ "$CLAUDE" = 1 ] && [ -d "$HOME/.claude" ]; then
    claude_hooks add
    say "Claude Code hooks added to ~/.claude/settings.json"
fi

zshrc add
say "zsh: $ZSHRC sources $SHARE/zellij-claude.zsh"

"$BIN/zellij-claude" ensure-watch
say "watcher running"

cat <<EOF

  zellij-claude is installed. Open a new terminal (or: source $ZSHRC), then

    zellij               pick or name a session (every session has a name)
    Ctrl p  u            reopen the last closed pane
    Ctrl t  u            reopen the last closed tab
    Alt u                reopen whatever you closed last
    claude-resume        open any Claude Code conversation where it lived

  Running sessions keep their status bar and save interval until they restart once;
  the keys work in them right away.

EOF
