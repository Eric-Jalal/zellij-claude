#!/bin/sh
# zellij-claude installer. Safe to run again (it updates in place).
#
#   ./install.sh               install or update
#   ./install.sh --link        symlink the scripts instead of copying (for hacking on them)
#   ./install.sh --icons plain no Nerd Font glyphs in the bars (default: nerd when the terminal has them)
#   ./install.sh --no-claude   skip the Claude Code hooks and status line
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
OWN_CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}/zellij-claude/config.ini
STATE=$HOME/.local/state/zellij-claude
RELEASE=https://github.com/Eric-Jalal/zellij-claude/releases/latest/download
TESTED=0.42.2
WASM="status-bar tab-bar zc-helper"

LINK=0 CLAUDE=1 UNINSTALL=0 ICONS=
while [ $# -gt 0 ]; do
    case $1 in
        --link) LINK=1 ;;
        --no-claude) CLAUDE=0 ;;
        --uninstall) UNINSTALL=1 ;;
        --icons) shift; ICONS=${1:-} ;;
        --icons=*) ICONS=${1#--icons=} ;;
        -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m==>\033[0m %s\n' "$*" >&2; }

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
command -v zellij >/dev/null || { echo "zellij is required (https://zellij.dev)" >&2; exit 1; }

HOOK="$BIN/zellij-claude hook"
# the hook that guards a session's memory runs before every tool call: it is a shell test that
# leaves at once unless some session has its memory switched off or moved
GUARD="[ -e $STATE/memory/restricted ] || exit 0; exec $BIN/zellij-claude hook"
LINE="$BIN/zellij-claude statusline"
ZSHRC=${ZDOTDIR:-$HOME}/.zshrc
SOURCE_LINE="[ -f \"$SHARE/zellij-claude.zsh\" ] && source \"$SHARE/zellij-claude.zsh\"  # zellij-claude"

# ------------------------------------------------------------------ helpers (python, no deps)

claude_settings() {  # add|remove
    [ -f "$HOME/.claude/settings.json" ] || [ "$1" = add ] || return 0
    mkdir -p "$HOME/.claude"
    [ -f "$HOME/.claude/settings.json" ] && cp "$HOME/.claude/settings.json" "$HOME/.claude/settings.json.bak-zellij-claude"
    python3 - "$1" "$HOOK" "$GUARD" "$LINE" <<'EOF'
import json, pathlib, sys
mode, hook, guard, line = sys.argv[1:5]
p = pathlib.Path.home() / ".claude/settings.json"
d = json.loads(p.read_text()) if p.exists() and p.read_text().strip() else {}
hooks = d.setdefault("hooks", {})
ours = {"SessionStart": hook, "Stop": hook, "SessionEnd": hook, "UserPromptSubmit": hook,
        "Notification": hook, "PreToolUse": guard}
for ev in set(ours) | set(hooks):
    groups = hooks.setdefault(ev, [])
    for g in groups:  # ours end in "zellij-claude hook", whatever version wrote them
        g["hooks"] = [h for h in g.get("hooks", []) if not h.get("command", "").endswith("zellij-claude hook")]
    groups[:] = [g for g in groups if g.get("hooks")]
    if mode == "add" and ev in ours:
        groups.append({"hooks": [{"type": "command", "command": ours[ev], "timeout": 10}]})
    if not groups:
        del hooks[ev]
if not hooks:
    del d["hooks"]
# the status line only where there is none: an existing one is the user's
current = (d.get("statusLine") or {}).get("command", "")
if mode == "add" and "statusLine" not in d:
    d["statusLine"] = {"type": "command", "command": line}
elif mode == "remove" and current.endswith("zellij-claude statusline"):
    del d["statusLine"]
elif mode == "add" and not current.endswith("zellij-claude statusline") and "zellij-claude" not in current:
    print("keep")
p.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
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

# Nerd Font glyphs: Ghostty, kitty and WezTerm draw them without a patched font; elsewhere an
# installed Nerd Font is taken as a sign that the terminal uses one.
pick_icons() {
    case "${TERM_PROGRAM:-}:${TERM:-}" in
        ghostty:*|WezTerm:*|*:xterm-kitty|*:xterm-ghostty) echo nerd; return ;;
    esac
    if command -v fc-list >/dev/null 2>&1 && fc-list 2>/dev/null | grep -qi "nerd"; then echo nerd; return; fi
    if ls "$HOME/Library/Fonts" 2>/dev/null | grep -qi "nerd"; then echo nerd; return; fi
    echo plain
}

# ------------------------------------------------------------------ uninstall

if [ "$UNINSTALL" = 1 ]; then
    [ -f "$CONFIG" ] && python3 "$REPO/install/patch_config.py" "$CONFIG" --remove && say "config.kdl restored"
    claude_settings remove && say "Claude Code hooks removed"
    python3 "$REPO/install/permissions.py" remove "$PLUGINS"
    zshrc remove && say "zsh line removed from $ZSHRC"
    [ -x "$BIN/zellij-claude" ] && "$BIN/zellij-claude" stop-watch 2>/dev/null || true
    rm -f "$BIN/zellij-claude" "$BIN/claude-resume"
    for p in $WASM; do rm -f "$PLUGINS/$p.wasm"; done
    rm -rf "$SHARE"
    say "zellij-claude removed (its state stays in $STATE, its settings in $OWN_CONFIG)"
    exit 0
fi

# ------------------------------------------------------------------ install

ZV=$(zellij --version | awk '{print $NF}')
case $ZV in
    0.42.*) ;;
    *) warn "zellij $ZV: zellij-claude is tested with $TESTED; the bar plugins are built for 0.42" ;;
esac
case "$ICONS" in
    "") ICONS=$(pick_icons) ;;
    nerd|plain) ;;
    *) echo "--icons takes nerd or plain" >&2; exit 2 ;;
esac

install_file "$REPO/bin/zellij-claude" "$BIN/zellij-claude"
install_file "$REPO/bin/claude-resume" "$BIN/claude-resume"
install_file "$REPO/shell/zellij-claude.zsh" "$SHARE/zellij-claude.zsh"
install_file "$REPO/config.example.ini" "$SHARE/config.example.ini"
say "scripts in $BIN"

if [ ! -f "$OWN_CONFIG" ]; then
    mkdir -p "$(dirname "$OWN_CONFIG")"
    sed "s/^icons = nerd$/icons = $ICONS/" "$REPO/config.example.ini" > "$OWN_CONFIG"
    say "settings in $OWN_CONFIG (icons: $ICONS)"
else
    ICONS=$(sed -E -n 's/^icons *= *(nerd|plain) *$/\1/p' "$OWN_CONFIG" | head -1)
    ICONS=${ICONS:-nerd}
    say "settings kept: $OWN_CONFIG"
fi

mkdir -p "$PLUGINS"
if command -v cargo >/dev/null && rustup target list --installed 2>/dev/null | grep -q wasm32-wasip1; then
    say "building the plugins (cargo, wasm32-wasip1)"
    (cd "$REPO/plugins" && ZELLIJ_CLAUDE_BIN="$BIN/zellij-claude" cargo build --release --target wasm32-wasip1 --quiet)
    for p in $WASM; do
        cp "$REPO/plugins/target/wasm32-wasip1/release/$p.wasm" "$PLUGINS/$p.wasm.zc-new"
        mv "$PLUGINS/$p.wasm.zc-new" "$PLUGINS/$p.wasm"
    done
else
    say "downloading the prebuilt plugins (no Rust wasm32-wasip1 toolchain here)"
    command -v curl >/dev/null || { echo "curl is required to download the plugins" >&2; exit 1; }
    for p in $WASM; do
        if ! curl -fsSL "$RELEASE/$p.wasm" -o "$PLUGINS/$p.wasm.zc-new"; then
            rm -f "$PLUGINS/$p.wasm.zc-new"
            echo "could not download $p.wasm; install Rust and run: rustup target add wasm32-wasip1" >&2
            exit 1
        fi
        mv "$PLUGINS/$p.wasm.zc-new" "$PLUGINS/$p.wasm"
    done
fi
say "plugins in $PLUGINS"

python3 "$REPO/install/permissions.py" add "$PLUGINS"
say "plugin permissions granted"

if [ -f "$CONFIG" ]; then
    cp "$CONFIG" "$CONFIG.bak-zellij-claude"
else
    mkdir -p "$(dirname "$CONFIG")"
    zellij setup --dump-config > "$CONFIG"
fi
python3 "$REPO/install/patch_config.py" "$CONFIG" --plugins "$PLUGINS" --icons "$ICONS"
say "config.kdl patched (backup: $CONFIG.bak-zellij-claude)"

if [ "$CLAUDE" = 1 ] && [ -d "$HOME/.claude" ]; then
    kept=$(claude_settings add)
    say "Claude Code hooks added to ~/.claude/settings.json"
    if [ "$kept" = keep ]; then
        warn "your Claude Code status line is kept; to show branch, pull request and memory in it, add"
        warn "    \$($BIN/zellij-claude segment \"\$dir\" \"\$session_id\")   to its script"
    fi
fi

zshrc add
say "zsh: $ZSHRC sources $SHARE/zellij-claude.zsh"

"$BIN/zellij-claude" restart-watch
say "watcher running"

cat <<EOF

  zellij-claude is installed. Open a new terminal (or: source $ZSHRC), then

    zellij               pick or name a session (every session has a name)
    Alt g                the pane's menu: branch, pull request, update from the base branch, memory
    Ctrl p  u / g / m    reopen the last closed pane / the menu / Claude's memory on or off
    Ctrl t  u            reopen the last closed tab
    Alt u                reopen whatever you closed last
    claude-resume        open any Claude Code conversation where it lived

  Settings: $OWN_CONFIG  (auto-update is off until you turn it on there or in the menu)

  Sessions that are running keep their old bars until they restart once (Ctrl q, then
  zellij attach <name>: their Claude panes resume). New Claude sessions get the new hooks.

EOF
