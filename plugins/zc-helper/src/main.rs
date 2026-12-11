//! zc-helper: a background zellij plugin for zellij-claude.
//!
//! * The zellij-claude keys send it a `MessagePlugin`; it runs `zellij-claude` on the host, so
//!   nothing flashes on screen:
//!
//!   | name        | payload            | runs                                              |
//!   |-------------|--------------------|---------------------------------------------------|
//!   | `zc-reopen` | `pane` `tab` `last`| `zellij-claude reopen <payload>`                  |
//!   | `zc-menu`   | `open`             | `zellij-claude menu --pane <focused pane>`        |
//!   | `zc-memory` | `toggle`           | `zellij-claude memory-toggle --pane <focused>`    |
//!
//! * On load it runs `zellij-claude ensure-watch`, so every session (also one brought back from
//!   the session manager) has the watcher behind the bars and the reopen keys.
//!
//! Permissions (RunCommands, ReadApplicationState) are granted ahead in zellij's permissions.kdl.
use std::collections::BTreeMap;
use zellij_tile::prelude::*;

/// How the host runs zellij-claude: through /bin/sh, so the path is resolved on the user's machine
/// ($ZELLIJ_CLAUDE_BIN, else ~/.local/bin/zellij-claude). A build can bake another default in
/// with ZELLIJ_CLAUDE_BIN=/path cargo build ...
const DEFAULT_BIN: &str = match option_env!("ZELLIJ_CLAUDE_BIN") {
    Some(path) => path,
    None => "$HOME/.local/bin/zellij-claude",
};

fn zellij_claude(args: &[String]) {
    let script = format!("exec \"${{ZELLIJ_CLAUDE_BIN:-{}}}\" \"$@\"", DEFAULT_BIN);
    let mut cmd: Vec<&str> = vec!["/bin/sh", "-c", script.as_str(), "zellij-claude"];
    cmd.extend(args.iter().map(|s| s.as_str()));
    run_command(&cmd, BTreeMap::new());
}

#[derive(Default)]
struct State {
    granted: bool,
    session: Option<String>,
    server_pid: Option<u32>,
    tabs: Vec<TabInfo>,
    panes: PaneManifest,
    pending: Vec<Vec<String>>,
    watch_started: bool,
}

register_plugin!(State);

impl ZellijPlugin for State {
    fn load(&mut self, _configuration: BTreeMap<String, String>) {
        set_selectable(false);
        zc_ui::request_permission_in_turn(&[
            PermissionType::RunCommands,
            PermissionType::ReadApplicationState,
        ]);
        subscribe(&[
            EventType::PermissionRequestResult,
            EventType::ModeUpdate,
            EventType::TabUpdate,
            EventType::PaneUpdate,
        ]);
        self.server_pid = Some(get_plugin_ids().zellij_pid);
        // launched by a keybinding in a session without load_plugins: it opens as a floating
        // pane, so get out of sight at once
        hide_self();
    }

    fn update(&mut self, event: Event) -> bool {
        match event {
            Event::PermissionRequestResult(PermissionStatus::Granted) => self.granted = true,
            Event::ModeUpdate(mode_info) => {
                if mode_info.session_name.is_some() {
                    self.session = mode_info.session_name;
                }
            },
            Event::TabUpdate(tabs) => self.tabs = tabs,
            Event::PaneUpdate(panes) => self.panes = panes,
            _ => {},
        }
        self.flush();
        false
    }

    fn pipe(&mut self, message: PipeMessage) -> bool {
        let payload = message.payload.unwrap_or_default();
        let command: Option<Vec<&str>> = match (message.name.as_str(), payload.as_str()) {
            ("zc-reopen", "pane") | ("zc-reopen", "tab") | ("zc-reopen", "last") => {
                Some(vec!["reopen", payload.as_str()])
            },
            ("zc-reopen", "") => Some(vec!["reopen", "last"]),
            ("zc-menu", _) => Some(vec!["menu"]),
            ("zc-memory", _) => Some(vec!["memory-toggle"]),
            _ => None,
        };
        if let Some(command) = command {
            let mut command: Vec<String> = command.iter().map(|s| s.to_string()).collect();
            if message.name != "zc-reopen" {
                // the pane the key was pressed in (the host's own view of the focus is a second old)
                if let Some(pane) = zc_ui::focused_terminal(&self.tabs, &self.panes) {
                    command.push("--pane".to_string());
                    command.push(pane.to_string());
                }
            }
            self.pending.push(command);
            self.flush();
        }
        false
    }

    fn render(&mut self, _rows: usize, _cols: usize) {}
}

impl State {
    fn flush(&mut self) {
        if !self.granted {
            return;
        }
        let mut target: Vec<String> = vec![];
        if let Some(session) = &self.session {
            target = vec!["--session".to_string(), session.clone()];
        } else if let Some(pid) = self.server_pid {
            target = vec!["--server-pid".to_string(), pid.to_string()];
        }
        if !self.watch_started {
            self.watch_started = true;
            zellij_claude(&["ensure-watch".to_string()]);
        }
        for mut command in self.pending.drain(..) {
            command.extend(target.iter().cloned());
            zellij_claude(&command);
        }
    }
}
