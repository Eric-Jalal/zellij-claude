<div align="center">

# zellij-claude

**Your zellij sessions survive anything. Crashes, reboots, a pane you closed by mistake.<br>
And every Claude Code conversation comes back exactly where it was.**

[![zellij 0.42](https://img.shields.io/badge/zellij-0.42-a6e3a1?style=flat-square&labelColor=1e1e2e)](https://zellij.dev)
[![Claude Code](https://img.shields.io/badge/Claude_Code-resumes-cba6f7?style=flat-square&labelColor=1e1e2e)](https://docs.anthropic.com/en/docs/claude-code)
[![plugins](https://img.shields.io/badge/plugins-Rust_%E2%86%92_WASM-fab387?style=flat-square&labelColor=1e1e2e)](plugins)
[![macOS](https://img.shields.io/badge/macOS-tested-89b4fa?style=flat-square&labelColor=1e1e2e)](#compatibility)
[![license](https://img.shields.io/badge/license-MIT-f9e2af?style=flat-square&labelColor=1e1e2e)](LICENSE)

<img src="docs/hero.svg" alt="zellij with zellij-claude: a Claude Code pane resumed after a reboot, a closed pane reopened, and the status bar showing the u Reopen key" width="900">

</div>

---

## Why

[zellij](https://zellij.dev) can resurrect a session after it dies. In practice that leaves gaps:

| What happens | Plain zellij | With zellij-claude |
|---|---|---|
| The machine reboots, or the zellij server crashes | Tabs come back; every command pane waits for Enter and **Claude Code starts a brand new conversation** | Every Claude pane runs `claude --resume <its id>` and carries on |
| You close a pane or a tab by mistake | Gone | **`Ctrl p u`** / **`Ctrl t u`** / **`Alt u`** brings it back, same tab, same place, same directory |
| The layout is saved | Every **60 seconds** (what you did in the last minute is lost) | Every second |
| You run `zellij` | A random name like `adept-salamander` | It lists your sessions and **asks for a name** |
| A busy session on macOS | Can die with `Too many open files (os error 24)`: shells start with a limit of 256 | The server starts with a high limit |
| The session came back some other way (session manager, a skipped step) | Stuck with fresh conversations | A watcher notices within seconds and **revives the Claude panes in place** |

## Install

```sh
git clone https://github.com/Eric-Jalal/zellij-claude
cd zellij-claude
./install.sh
```

Then open a new terminal. That is it.

**Needs:** zellij 0.42, Python 3, zsh. Rust with `rustup target add wasm32-wasip1` builds the two plugins locally; without it the installer downloads them from the [latest release](https://github.com/Eric-Jalal/zellij-claude/releases/latest).

<details>
<summary><b>What the installer changes</b> (all of it undone by <code>./install.sh --uninstall</code>)</summary>

| Where | What |
|---|---|
| `~/.local/bin/` | `zellij-claude`, `claude-resume` |
| `~/.config/zellij/plugins/` | `status-bar.wasm` (zellij's status bar plus the reopen hints), `zc-helper.wasm` (runs the reopen keys in the background) |
| `~/.config/zellij/config.kdl` | the three keys, the status bar alias, the helper, `serialization_interval 1`, `on_force_close "detach"`. Every change sits between `// >>> zellij-claude` and `// <<< zellij-claude`; a line it replaces is kept and restored on uninstall. Your own bindings win: if `u` is already taken, it is left alone. A backup is saved as `config.kdl.bak-zellij-claude` |
| zellij's `permissions.kdl` | grants the two plugins their permissions up front, so no prompt appears in a one-line status bar |
| `~/.claude/settings.json` | `SessionStart`, `Stop`, `SessionEnd` hooks that record which conversation runs in which pane (skip with `--no-claude`) |
| `~/.zshrc` | one `source` line for the `zellij` wrapper |

Options: `--link` symlinks the scripts (for hacking on them), `--no-claude`, `--uninstall`. Paths follow `ZELLIJ_CLAUDE_PREFIX` and `ZELLIJ_CONFIG_DIR`.
</details>

## Keys

| Key | Does |
|---|---|
| <kbd>Ctrl</kbd> <kbd>p</kbd> then <kbd>u</kbd> | reopen the last closed **pane** (closing a tab's only pane counts) |
| <kbd>Ctrl</kbd> <kbd>t</kbd> then <kbd>u</kbd> | reopen the last closed **tab**, with its splits, sizes and directories, at its old position |
| <kbd>Alt</kbd> <kbd>u</kbd> | reopen **whatever you closed last** |

The status bar shows them, the way zellij shows every other key: `u Reopen` in pane and tab mode, and `Alt + … <u> Reopen` in normal mode when the terminal is wide enough.

What comes back:

- **Claude Code panes** resume their conversation (`claude --resume <id>`), in the directory the conversation started in.
- **Shells** open in the directory they were in.
- **Other commands** (`npm run dev`, a log tail…) come back paused: press <kbd>Enter</kbd> to run them again, so nothing reruns by surprise.

The last 30 closes per session are remembered. `zellij-claude closed` lists them.

## Sessions always have a name

```text
$ zellij
zellij sessions
  1) api [Created 2days 4h ago]
  2) notes [Created 6days ago] (EXITED - attach to resurrect)
session (number or name): work
```

Pick a number to attach (or resurrect), or type a new name. `zellij -l compact` asks too. `zellij attach x`, `zellij -s x` and every `zellij action …` work as before.

## How it works

```mermaid
flowchart LR
    subgraph live["While you work"]
        H["Claude Code hooks<br/>SessionStart · Stop · SessionEnd"] --> S["snapshot<br/>pane → conversation id"]
        W["watcher<br/>reads zellij's session files every second"] --> C["closed panes and tabs<br/>(last 30 per session)"]
        W --> L["last good layout<br/>per server"]
    end
    subgraph back["Coming back"]
        A["zellij attach work<br/>(the zsh wrapper)"] --> F["fix: rewrite the saved layout<br/>claude → claude --resume id"]
        F --> R["zellij resurrects:<br/>conversations resume"]
        M["resurrected some other way"] --> V["watcher revives held Claude panes<br/>in place, tab by tab"]
        K["Ctrl p u · Ctrl t u · Alt u"] --> P["zc-helper plugin → zellij-claude reopen"]
    end
    S --> F
    S --> V
    L --> V
    C --> P
```

- **`zellij-claude`** is one Python file, no dependencies. Claude Code hooks tell it which conversation runs in which pane; it matches panes to zellij's saved layout by geometry.
- **Before you attach** to a dead session, the shell wrapper runs `zellij-claude sync`: the saved layout is rewritten so each Claude pane starts with `--resume` (and without zellij's "press Enter" pause).
- **The watcher** (`zellij-claude watch`, one per machine, started on demand, exits when no session runs) reads zellij's session files once a second. When panes or tabs disappear it stores how to bring them back. When a session comes back without the fix, it closes and reopens each affected tab with the Claude panes resuming, only where nothing runs yet, and only with a single client attached.
- **Two small WASM plugins.** `status-bar` is zellij 0.42.2's own status bar with the reopen hints added. `zc-helper` receives the reopen keys (`MessagePlugin`) and runs `zellij-claude reopen` on the host, so nothing flashes on screen.

## Commands

```text
zellij-claude check          dry run: what a resurrection would resume, pane by pane
zellij-claude closed [NAME]  what can be reopened
zellij-claude reopen pane|tab|last [--session NAME]
zellij-claude revive NAME    put a session's held Claude panes back on their conversations now
zellij-claude sync           prepare dead sessions (the wrapper runs it)
claude-resume [TEXT]         pick any recent Claude Code conversation and reopen it in its zellij tab
```

Everything it does is logged to `~/.local/state/zellij-claude/log`.

## FAQ

<details>
<summary><b>How do I restore a zellij session after a reboot or a crash?</b></summary>

`zellij attach <name>`. zellij resurrects the tabs and panes from its cache; with zellij-claude the Claude Code panes resume their conversations, shells open in their directories and other commands wait for Enter. With `serialization_interval 1` the layout is at most a second old.
</details>

<details>
<summary><b>Can I reopen a closed pane or tab in zellij (undo close)?</b></summary>

Not in plain zellij. With zellij-claude: <kbd>Ctrl</kbd> <kbd>p</kbd> <kbd>u</kbd> for a pane, <kbd>Ctrl</kbd> <kbd>t</kbd> <kbd>u</kbd> for a tab, <kbd>Alt</kbd> <kbd>u</kbd> for whatever was closed last.
</details>

<details>
<summary><b>zellij crashed with "Too many open files (os error 24)"</b></summary>

On macOS, processes started from the GUI usually get a soft limit of 256 open files, terminal shells included, and a zellij server started from such a shell inherits it. Each pane and each plugin (the tab bar and status bar of every tab) holds file handles, so a session with a dozen tabs reaches 256 and the server dies, often while resurrecting. The wrapper raises the soft limit before zellij starts. A server that is already running keeps its old limit until it restarts once.
</details>

<details>
<summary><b>Claude Code started a new conversation in every pane after zellij came back</b></summary>

That is what plain resurrection does: it reruns `claude`. zellij-claude records each pane's conversation through Claude Code's hooks and makes the pane run `claude --resume <id>`. If it happened before you installed zellij-claude, `claude-resume` lists recent conversations and reopens one in its old tab.
</details>

<details>
<summary><b>Does it work with tmux?</b></summary>

No, it is built on zellij's session files and plugin system.
</details>

## Compatibility

- **zellij 0.42.x.** The status bar is a fork of 0.42.2's; the helper uses the 0.42 plugin API. Other versions get a warning from the installer.
- **macOS:** tested end to end (`tests/`). **Linux:** the paths follow zellij's (`$XDG_RUNTIME_DIR`, `~/.cache/zellij`, `/proc`), not tested yet; reports welcome.
- **zsh** for the wrapper (named sessions, file limit). Reopen, resurrection and revive do not depend on the shell.
- Running sessions pick up the keys at once (zellij reloads its config) but keep their status bar and 60 s save interval until they restart once.

## Tests

```sh
tests/e2e_reopen.py   # drives a real zellij client in a pty: status bar hints, all three keys, directories
tests/e2e_crash.py    # kills a zellij server and checks both ways back: watcher revive and sync + fix
```

Both run in throwaway sessions and leave your own sessions alone.

## Uninstall

```sh
./install.sh --uninstall
```

## Credits

`plugins/status-bar` is a modified copy of [zellij](https://github.com/zellij-org/zellij)'s status-bar plugin (MIT, Copyright (c) 2020 Zellij contributors). zellij-claude is MIT licensed.
