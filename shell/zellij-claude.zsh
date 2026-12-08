# zellij-claude for zsh. Source it from ~/.zshrc (install.sh adds the line):
#
#   source ~/.local/share/zellij-claude/zellij-claude.zsh
#
# It wraps the `zellij` command so that
#   - every session has a name: plain `zellij` (or `zellij -l layout`) lists the sessions and asks
#     which one to attach to or what to call the new one;
#   - the zellij server gets a high open-files limit: a terminal app on macOS hands its shells 256,
#     and a zellij server with many panes and tabs dies with "Too many open files" (os error 24);
#   - dead sessions are prepared before attaching (`zellij-claude sync`): every Claude Code pane
#     resumes its conversation instead of starting fresh;
#   - the watcher that remembers closed panes and tabs is running (`zellij-claude ensure-watch`).

: ${ZELLIJ_CLAUDE_BIN:=$HOME/.local/bin/zellij-claude}

# Ask for a session: a number from the list, or a name (existing or new). Sets REPLY.
_zellij_claude_pick() {
    local -a lines names
    local line reply
    lines=("${(@f)$(command zellij list-sessions --no-formatting 2>/dev/null)}")
    for line in $lines; do
        [[ -z $line ]] && continue
        names+=("${line%% *}")
        (( ${#names} == 1 )) && print -P "%Bzellij sessions%b"
        print "  ${#names}) $line"
    done
    while true; do
        if (( ${#names} )); then
            read -r "reply?session (number or name): " || return 1
        else
            read -r "reply?name the new session: " || return 1
        fi
        if [[ $reply == <-> ]] && (( reply >= 1 && reply <= ${#names} )); then
            REPLY=$names[$reply]
            return 0
        elif [[ $reply =~ '^[A-Za-z0-9._-]+$' ]]; then
            REPLY=$reply
            return 0
        elif [[ -z $reply ]]; then
            print "every session needs a name (letters, digits, . _ -); Ctrl-C to cancel"
        else
            print "use letters, digits, . _ - only"
        fi
    done
}

zellij() {
    case "$1" in
        action|run|edit|ls|list-sessions|list-aliases|k|kill-session|ka|kill-all-sessions|d|delete-session|da|delete-all-sessions|setup|pipe|plugin|convert-config|convert-layout|convert-theme|-h|--help|-V|--version)
            command zellij "$@"
            return
            ;;
    esac
    # the server inherits this; raise the soft limit only
    ulimit -S -n 61440 2>/dev/null || ulimit -S -n 10240 2>/dev/null
    if [[ -x $ZELLIJ_CLAUDE_BIN ]]; then
        "$ZELLIJ_CLAUDE_BIN" sync
        "$ZELLIJ_CLAUDE_BIN" ensure-watch
    fi
    local a named=0
    for a in "$@"; do
        case $a in
            -s|--session|--session=*|attach|a) named=1 ;;
        esac
    done
    if (( ! named )) && { (( $# == 0 )) || [[ $1 == -* || $1 == options ]]; }; then
        _zellij_claude_pick || return 1
        if command zellij list-sessions --no-formatting --short 2>/dev/null | grep -qxF -- "$REPLY"; then
            (( $# )) && print "zellij: '$REPLY' exists, attaching to it (ignoring: $*)"
            command zellij attach "$REPLY"
        else
            command zellij --session "$REPLY" "$@"
        fi
        return
    fi
    command zellij "$@"
}
