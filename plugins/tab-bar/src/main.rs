//! The zellij tab bar in the zellij-claude look, after NvChad's tabufline: the session in a
//! block of the mode's colour, flat numbered tabs, the active one raised, and behind a tab's
//! name the marks `zellij-claude watch` sends for it (a conflict, a Claude that is done ...).
//!
//! A fork of zellij 0.42.2's default-plugins/tab-bar (MIT, see LICENSE-zellij.md): the events,
//! the mouse handling and the way tabs collapse around the active one are upstream's.
use std::cmp::{max, min};
use std::collections::BTreeMap;

use zellij_tile::prelude::actions::Action;
use zellij_tile::prelude::*;

use zc_ui::{clip, fill, Feed, Icons, Line, Theme, UiState};

/// A painted piece of the bar; a click on it goes to `tab_index` (0-based) when it has one.
#[derive(Default, Clone)]
struct Part {
    line: Line,
    tab_index: Option<usize>,
}

#[derive(Default)]
struct State {
    tabs: Vec<TabInfo>,
    active_tab_idx: usize, // 1-based, as zellij counts tabs
    mode_info: ModeInfo,
    parts: Vec<Part>,
    hide_swap_layout_indication: bool,
    icons: Icons,
    ui: UiState,
    feed: Feed,
    panes: PaneManifest,
    plugin_id: u32,
    timer_set: bool,
}

register_plugin!(State);

impl ZellijPlugin for State {
    fn load(&mut self, configuration: BTreeMap<String, String>) {
        self.hide_swap_layout_indication = configuration
            .get("hide_swap_layout_indication")
            .map(|s| s == "true")
            .unwrap_or(false);
        self.icons = Icons::from_config(&configuration);
        set_selectable(false);
        // granted ahead in zellij's permissions.kdl: a one-line bar cannot show the prompt
        zc_ui::request_permission_in_turn(&[
            PermissionType::ReadApplicationState,
            PermissionType::ChangeApplicationState,
            PermissionType::ReadCliPipes,
        ]);
        self.plugin_id = get_plugin_ids().plugin_id;
        set_timeout(0.5);
        self.timer_set = true;
        subscribe(&[
            EventType::Timer,
            EventType::TabUpdate,
            EventType::PaneUpdate,
            EventType::ModeUpdate,
            EventType::Mouse,
        ]);
    }

    fn update(&mut self, event: Event) -> bool {
        let mut should_render = false;
        match event {
            Event::ModeUpdate(mode_info) => {
                if self.mode_info != mode_info {
                    should_render = true;
                }
                self.mode_info = mode_info;
                self.feed.session = self.mode_info.session_name.clone();
            },
            Event::PaneUpdate(panes) => self.panes = panes,
            Event::Timer(_) => {
                // what the watcher left for this session (see zc_ui::Feed)
                // only the bar on screen keeps a timer; the others wake up with their tab
                self.timer_set = zc_ui::on_screen(&self.tabs, &self.panes, self.plugin_id);
                if self.timer_set {
                    if self.take_feed() {
                        should_render = true;
                    }
                    set_timeout(Feed::EVERY);
                }
            },
            Event::TabUpdate(tabs) => {
                if let Some(active_tab_index) = tabs.iter().position(|t| t.active) {
                    let active_tab_idx = active_tab_index + 1;
                    if self.active_tab_idx != active_tab_idx || self.tabs != tabs {
                        should_render = true;
                    }
                    self.active_tab_idx = active_tab_idx;
                    self.tabs = tabs;
                    if !self.timer_set && zc_ui::on_screen(&self.tabs, &self.panes, self.plugin_id) {
                        self.take_feed();
                        set_timeout(Feed::EVERY);
                        self.timer_set = true;
                    }
                }
            },
            Event::Mouse(me) => match me {
                Mouse::LeftClick(_, col) => {
                    if let Some(index) = self.clicked_tab(col) {
                        if index + 1 != self.active_tab_idx {
                            switch_tab_to((index + 1) as u32);
                        }
                    }
                },
                Mouse::ScrollUp(_) => {
                    switch_tab_to(min(self.active_tab_idx + 1, self.tabs.len()) as u32);
                },
                Mouse::ScrollDown(_) => {
                    switch_tab_to(max(self.active_tab_idx.saturating_sub(1), 1) as u32);
                },
                _ => {},
            },
            _ => {},
        }
        should_render
    }

    /// The same data can be piped in by hand under the name "zc-ui"; the watcher itself leaves
    /// it in a file (see zc_ui::Feed).
    fn pipe(&mut self, message: PipeMessage) -> bool {
        if message.name != zc_ui::PIPE {
            return false;
        }
        match message.payload.as_deref().and_then(UiState::parse) {
            Some(ui) => {
                let icons = ui.icons(self.icons);
                let changed = ui.tabs != self.ui.tabs || icons != self.icons;
                self.icons = icons;
                self.ui = ui;
                changed
            },
            None => false,
        }
    }

    fn render(&mut self, _rows: usize, cols: usize) {
        if self.tabs.is_empty() {
            return;
        }
        let theme = Theme::new(&self.mode_info.style.colors);
        self.parts = self.bar(&theme, cols);
        let output: String = self.parts.iter().map(|p| p.line.text.as_str()).collect();
        print!("{}{}", output, fill(theme.bar));
    }
}

impl State {
    /// Takes the session's data when the watcher wrote something new; true when the marks changed.
    fn take_feed(&mut self) -> bool {
        match self.feed.poll() {
            Some(ui) => {
                let icons = ui.icons(self.icons);
                let changed = ui.tabs != self.ui.tabs || icons != self.icons;
                self.icons = icons;
                self.ui = ui;
                changed
            },
            None => false,
        }
    }

    fn clicked_tab(&self, col: usize) -> Option<usize> {
        let mut start = 0;
        for part in &self.parts {
            if col >= start && col < start + part.line.len {
                return part.tab_index;
            }
            start += part.line.len;
        }
        None
    }

    fn bar(&self, theme: &Theme, cols: usize) -> Vec<Part> {
        let active = self.tabs.iter().position(|t| t.active).unwrap_or(0);
        let mut all: Vec<Part> = self.tabs.iter().map(|t| self.tab(t, theme)).collect();
        let prefix = self.session(theme, cols);
        let layout = if self.hide_swap_layout_indication {
            None
        } else {
            self.tabs.get(active).and_then(|t| self.swap_layout(t, theme))
        };
        let taken = prefix.line.len + layout.as_ref().map(|l| l.len + 1).unwrap_or(0);
        if taken + all[active].line.len > cols {
            return vec![prefix];
        }

        let mut after = all.split_off(active);
        let mut before = all;
        let mut shown = vec![after.remove(0)];
        fit_around(&mut before, &mut after, &mut shown, cols - taken, theme);

        let mut parts = vec![prefix];
        parts.append(&mut shown);
        if let Some(layout) = layout {
            let used: usize = parts.iter().map(|p| p.line.len).sum();
            let mut right = Line::new();
            right.pad(cols.saturating_sub(used + layout.len), theme.bar);
            right.add(&layout);
            parts.push(Part {
                line: right,
                tab_index: None,
            });
        }
        parts
    }

    /// The session's name in a block of the mode's colour (so the mode shows up here too).
    fn session(&self, theme: &Theme, cols: usize) -> Part {
        let colour = theme.mode(self.mode_info.mode);
        let name = match (&self.mode_info.session_name, self.mode_info.style.hide_session_name) {
            (Some(name), false) => clip(name, 24),
            _ => "zellij".to_string(),
        };
        let icon = self.icons.session();
        let text = if icon.is_empty() {
            format!(" {} ", name)
        } else {
            format!(" {} {} ", icon, name)
        };
        let mut line = Line::new();
        if text.chars().count() + 2 <= cols {
            line.push(&text, theme.bar, colour, true);
            line.push(self.icons.close(), colour, theme.bar, false);
            line.push(" ", theme.bar, theme.bar, false);
        }
        Part {
            line,
            tab_index: None,
        }
    }

    fn tab(&self, tab: &TabInfo, theme: &Theme) -> Part {
        let renaming = tab.active && self.mode_info.mode == InputMode::RenameTab;
        let name = if renaming && tab.name.is_empty() {
            "Enter name...".to_string()
        } else {
            clip(&tab.name, 32)
        };
        let (bg, text, number) = if tab.active {
            (theme.raised, theme.fg, theme.mode(self.mode_info.mode))
        } else {
            (theme.bar, theme.dim, theme.dim)
        };
        // an inactive tab is as wide as an active one, so nothing jumps when the focus moves
        let edge = |glyph: &'static str| if tab.active { glyph } else { " " };
        let mut line = Line::new();
        if !self.icons.open().is_empty() {
            line.push(edge(self.icons.open()), theme.raised, theme.bar, false);
        }
        line.push(&format!(" {} ", tab.position + 1), number, bg, true);
        line.push(&name, text, bg, tab.active);
        if tab.is_fullscreen_active {
            line.push(&format!(" {}", self.icons.fullscreen()), theme.orange, bg, false);
        }
        if tab.is_sync_panes_active {
            line.push(&format!(" {}", self.icons.sync()), theme.orange, bg, false);
        }
        for mark in self.ui.tabs.get(&tab.position.to_string()).into_iter().flatten() {
            line.push(" ", bg, bg, false);
            line.push(&mark.t, theme.role(&mark.c), bg, mark.b);
        }
        // one coloured cell for every other client looking at this tab
        for client in &tab.other_focused_clients {
            if let Some(colour) = client_id_to_colors(
                *client,
                self.mode_info.style.colors.multiplayer_user_colors,
            ) {
                line.push(" ", bg, bg, false);
                line.push("▌", colour.0, bg, false);
            }
        }
        line.push(" ", bg, bg, false);
        if !self.icons.close().is_empty() {
            line.push(edge(self.icons.close()), theme.raised, theme.bar, false);
        }
        Part {
            line,
            tab_index: Some(tab.position),
        }
    }

    /// The swap layout in use and the keys that change it, at the right end.
    fn swap_layout(&self, tab: &TabInfo, theme: &Theme) -> Option<Line> {
        let name = tab.active_swap_layout_name.as_ref()?;
        let binds = self.mode_info.get_mode_keybinds();
        let keys: Vec<KeyWithModifier> = [Action::PreviousSwapLayout, Action::NextSwapLayout]
            .iter()
            .filter_map(|wanted| {
                binds
                    .iter()
                    .find(|(_, actions)| actions.len() == 1 && actions[0].shallow_eq(wanted))
                    .map(|(key, _)| key.clone())
            })
            .collect();
        let mut line = Line::new();
        if keys.len() == 2 && keys[0].key_modifiers == keys[1].key_modifiers {
            let modifiers: Vec<String> = keys[0].key_modifiers.iter().map(|m| m.to_string()).collect();
            if !modifiers.is_empty() {
                line.push(&format!("{} ", modifiers.join(" ")), theme.dim, theme.bar, false);
            }
            line.push(
                &format!("{}{} ", keys[0].bare_key, keys[1].bare_key),
                theme.mode(self.mode_info.mode),
                theme.bar,
                true,
            );
        }
        let icon = self.icons.layout();
        let colour = if tab.is_swap_layout_dirty { theme.dim } else { theme.fg };
        if !icon.is_empty() {
            line.push(&format!("{} ", icon), colour, theme.bar, false);
        }
        line.push(&format!("{} ", name.to_lowercase()), colour, theme.bar, false);
        Some(line)
    }
}

fn more(count: usize, left: bool, tab_index: usize, theme: &Theme) -> Part {
    if count == 0 {
        return Part::default();
    }
    let text = match (left, count < 10000) {
        (true, true) => format!(" ← +{} ", count),
        (true, false) => " ← +many ".to_string(),
        (false, true) => format!(" +{} → ", count),
        (false, false) => " +many → ".to_string(),
    };
    let mut line = Line::new();
    line.push(&text, theme.dim, theme.bar, true);
    Part {
        line,
        tab_index: Some(tab_index),
    }
}

/// Adds tabs left and right of the active one while they fit; what does not fit collapses into
/// "← +3" and "+2 →" (zellij's own way of doing it).
fn fit_around(
    before: &mut Vec<Part>,
    after: &mut Vec<Part>,
    shown: &mut Vec<Part>,
    cols: usize,
    theme: &Theme,
) {
    let mut middle: usize = shown.iter().map(|p| p.line.len).sum();
    let (mut total_left, mut total_right) = (0, 0);
    loop {
        let (left_count, right_count) = (before.len(), after.len());
        let collapsed_left = more(left_count, true, left_count.saturating_sub(1), theme);
        let collapsed_right = more(right_count, false, left_count + shown.len(), theme);
        let total = collapsed_left.line.len + middle + collapsed_right.line.len;
        if total > cols {
            break;
        }
        let left = before.last().map(|p| p.line.len).unwrap_or(usize::MAX);
        let right = after.first().map(|p| p.line.len).unwrap_or(usize::MAX);
        let with_left = left
            .saturating_add(total)
            .saturating_sub(if left_count == 1 { collapsed_left.line.len } else { 0 });
        let with_right = right
            .saturating_add(total)
            .saturating_sub(if right_count == 1 { collapsed_right.line.len } else { 0 });
        let (left_fits, right_fits) = (with_left <= cols, with_right <= cols);
        if (total_left <= total_right || !right_fits) && left_fits {
            let tab = before.pop().unwrap();
            middle += tab.line.len;
            total_left += tab.line.len;
            shown.insert(0, tab);
        } else if right_fits {
            let tab = after.remove(0);
            middle += tab.line.len;
            total_right += tab.line.len;
            shown.push(tab);
        } else {
            shown.insert(0, collapsed_left);
            shown.push(collapsed_right);
            break;
        }
    }
}
