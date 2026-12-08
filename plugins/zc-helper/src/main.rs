//! zc-helper: a background zellij plugin for zellij-claude.
//!
//! * The reopen shortcuts send it `MessagePlugin { name "zc-reopen"; payload "pane"|"tab"|"last" }`;
//!   it runs `zellij-claude reopen <payload>` on the host, so nothing flashes on screen.
//! * On load it runs `zellij-claude ensure-watch`, so every session (also one brought back from the
//!   session manager) has the watcher that remembers closed panes and tabs.
//!
//! Permissions (RunCommands, ReadApplicationState) are granted ahead in zellij's permissions.kdl.
use std::collections::BTreeMap;
use zellij_tile::prelude::*;

/// The zellij-claude script; install.sh bakes its absolute path in at build time (a plugin's
/// commands run with the zellij server's PATH, which may not reach ~/.local/bin).
const ZC: &str = match option_env!("ZELLIJ_CLAUDE_BIN") {
    Some(path) => path,
    None => "zellij-claude",
};

#[derive(Default)]
struct State {
    granted: bool,
    session: Option<String>,
    server_pid: Option<u32>,
    pending: Vec<String>,
    watch_started: bool,
}

register_plugin!(State);

impl ZellijPlugin for State {
    fn load(&mut self, _configuration: BTreeMap<String, String>) {
        set_selectable(false);
        request_permission(&[PermissionType::RunCommands, PermissionType::ReadApplicationState]);
        subscribe(&[EventType::PermissionRequestResult, EventType::ModeUpdate]);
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
            _ => {},
        }
        self.flush();
        false
    }

    fn pipe(&mut self, message: PipeMessage) -> bool {
        if message.name == "zc-reopen" {
            let what = message.payload.unwrap_or_else(|| "last".to_string());
            if matches!(what.as_str(), "pane" | "tab" | "last") {
                self.pending.push(what);
            }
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
            run_command(&[ZC, "ensure-watch"], BTreeMap::new());
        }
        for what in self.pending.drain(..) {
            let mut cmd: Vec<&str> = vec![ZC, "reopen", what.as_str()];
            cmd.extend(target.iter().map(|s| s.as_str()));
            run_command(&cmd, BTreeMap::new());
        }
    }
}
