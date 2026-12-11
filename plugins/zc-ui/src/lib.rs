//! What the zellij-claude status bar and tab bar share:
//!
//! * the colours both take from the zellij theme (`Theme`),
//! * how a line is painted (`Line`) and which glyphs shape it (`Glyphs`),
//! * the data `zellij-claude watch` pipes into the session (`UiState`, pipe name `zc-ui`).
use serde::Deserialize;
use std::collections::BTreeMap;
use unicode_width::UnicodeWidthStr;
use zellij_tile::prelude::*;

/// Name of the pipe message that carries a `UiState` as JSON.
pub const PIPE: &str = "zc-ui";

pub type Color = PaletteColor;

// ------------------------------------------------------------------ theme

/// The few colours the bars use, taken from whatever theme zellij runs.
#[derive(Clone, Copy, Debug)]
pub struct Theme {
    /// the line's own background
    pub bar: Color,
    /// one step lighter than the bar: blocks, the active tab
    pub raised: Color,
    pub fg: Color,
    /// quiet text: labels, inactive tabs
    pub dim: Color,
    pub red: Color,
    pub green: Color,
    pub yellow: Color,
    pub blue: Color,
    pub magenta: Color,
    pub cyan: Color,
    pub orange: Color,
}

fn mix(a: Color, b: Color, t: f32) -> Option<Color> {
    match (a, b) {
        (PaletteColor::Rgb(a), PaletteColor::Rgb(b)) => {
            let m = |x: u8, y: u8| (x as f32 + (y as f32 - x as f32) * t).round() as u8;
            Some(PaletteColor::Rgb((m(a.0, b.0), m(a.1, b.1), m(a.2, b.2))))
        },
        _ => None,
    }
}

fn unset(c: Color) -> bool {
    matches!(c, PaletteColor::EightBit(0))
}

impl Theme {
    pub fn new(s: &Styling) -> Theme {
        let bar = s.text_unselected.background;
        let fg = s.text_unselected.base;
        let orange = s.text_unselected.emphasis_0;
        let yellow = s.exit_code_error.emphasis_0;
        Theme {
            bar,
            fg,
            // a terminal-palette theme has no RGB to mix: fall back to the theme's own greys
            raised: mix(bar, fg, 0.13).unwrap_or(s.text_selected.background),
            dim: mix(bar, fg, 0.55).unwrap_or(fg),
            red: s.exit_code_error.base,
            green: s.text_unselected.emphasis_2,
            yellow: if unset(yellow) { orange } else { yellow },
            blue: s.ribbon_unselected.emphasis_2,
            magenta: s.text_unselected.emphasis_3,
            cyan: s.text_unselected.emphasis_1,
            orange,
        }
    }

    /// The colour a mode is shown in, on both bars.
    pub fn mode(&self, mode: InputMode) -> Color {
        match mode {
            InputMode::Normal => self.blue,
            InputMode::Locked => self.red,
            InputMode::Pane | InputMode::RenamePane | InputMode::Tmux => self.green,
            InputMode::Tab | InputMode::RenameTab => self.cyan,
            InputMode::Resize | InputMode::Prompt => self.orange,
            InputMode::Move | InputMode::Session => self.magenta,
            InputMode::Scroll | InputMode::Search | InputMode::EnterSearch => self.yellow,
        }
    }

    /// A colour by the name the host uses in its spans.
    pub fn role(&self, name: &str) -> Color {
        match name {
            "red" => self.red,
            "green" => self.green,
            "yellow" => self.yellow,
            "blue" => self.blue,
            "magenta" => self.magenta,
            "cyan" => self.cyan,
            "orange" => self.orange,
            "dim" => self.dim,
            _ => self.fg,
        }
    }
}

// ------------------------------------------------------------------ glyphs

#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub enum Icons {
    /// Nerd Font glyphs (Ghostty, kitty and WezTerm carry them built in)
    #[default]
    Nerd,
    /// plain Unicode, any font
    Plain,
}

impl Icons {
    pub fn from_config(configuration: &BTreeMap<String, String>) -> Icons {
        match configuration.get("icons").map(|s| s.as_str()) {
            Some("plain") | Some("none") | Some("ascii") => Icons::Plain,
            _ => Icons::Nerd,
        }
    }

    /// Ends a block that sits on the left: painted in the block's colour on what follows.
    pub fn close(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{e0bc}",
            Icons::Plain => "",
        }
    }

    /// Starts a block that sits on the right: painted in the block's colour on what precedes.
    pub fn open(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{e0ba}",
            Icons::Plain => "",
        }
    }

    pub fn mode(&self, mode: InputMode) -> &'static str {
        if *self == Icons::Plain {
            return "";
        }
        match mode {
            InputMode::Normal => "\u{f120}",                      // terminal
            InputMode::Locked => "\u{f023}",                      // lock
            InputMode::Pane | InputMode::Tmux => "\u{f0db}",      // columns
            InputMode::Tab => "\u{f24d}",                         // clone
            InputMode::Resize => "\u{f0b2}",                      // arrows-alt
            InputMode::Move => "\u{f047}",                        // arrows
            InputMode::Scroll | InputMode::Search | InputMode::EnterSearch => "\u{f002}", // search
            InputMode::Session => "\u{f1b3}",                     // cubes
            InputMode::RenameTab | InputMode::RenamePane => "\u{f040}", // pencil
            InputMode::Prompt => "\u{f128}",                      // question
        }
    }

    pub fn session(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{f1b3}",
            Icons::Plain => "",
        }
    }

    pub fn folder(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{f07b}",
            Icons::Plain => "",
        }
    }

    pub fn fullscreen(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{f065}",
            Icons::Plain => "[F]",
        }
    }

    pub fn sync(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{f021}",
            Icons::Plain => "[S]",
        }
    }

    pub fn layout(&self) -> &'static str {
        match self {
            Icons::Nerd => "\u{f009}",
            Icons::Plain => "",
        }
    }
}

// ------------------------------------------------------------------ painting

/// One painted piece of a line: the escape codes and how many cells they take.
#[derive(Default, Clone, Debug)]
pub struct Line {
    pub text: String,
    pub len: usize,
}

fn code(c: Color, base: u8) -> String {
    match c {
        PaletteColor::Rgb((r, g, b)) => format!("{};2;{};{};{}", base, r, g, b),
        PaletteColor::EightBit(n) => format!("{};5;{}", base, n),
    }
}

impl Line {
    pub fn new() -> Line {
        Line::default()
    }

    pub fn push(&mut self, s: &str, fg: Color, bg: Color, bold: bool) -> &mut Line {
        if s.is_empty() {
            return self;
        }
        self.text.push_str(&format!(
            "\u{1b}[0;{}{};{}m",
            if bold { "1;" } else { "" },
            code(fg, 38),
            code(bg, 48)
        ));
        self.text.push_str(s);
        self.len += s.width();
        self
    }

    pub fn add(&mut self, other: &Line) -> &mut Line {
        self.text.push_str(&other.text);
        self.len += other.len;
        self
    }

    pub fn pad(&mut self, cells: usize, bg: Color) -> &mut Line {
        if cells > 0 {
            self.push(&" ".repeat(cells), bg, bg, false);
        }
        self
    }
}

/// Paints the rest of the terminal line in `bg`.
pub fn fill(bg: Color) -> String {
    format!("\u{1b}[0;{}m\u{1b}[0K", code(bg, 48))
}

/// Cuts `s` to `cells` terminal cells, ending in an ellipsis when something was cut.
pub fn clip(s: &str, cells: usize) -> String {
    if s.width() <= cells {
        return s.to_string();
    }
    let mut out = String::new();
    for ch in s.chars() {
        let mut next = out.clone();
        next.push(ch);
        if next.width() + 1 > cells {
            break;
        }
        out = next;
    }
    out.push('…');
    out
}

// ------------------------------------------------------------------ data from the host

/// A piece of text in a named colour; `p` is its priority (1 stays longest, 9 goes first).
#[derive(Deserialize, Default, Clone, PartialEq, Debug)]
pub struct Span {
    pub t: String,
    #[serde(default)]
    pub c: String,
    #[serde(default)]
    pub p: u8,
    #[serde(default)]
    pub b: bool,
}

/// A right-hand module: an icon in a coloured box and a text beside it.
#[derive(Deserialize, Default, Clone, PartialEq, Debug)]
pub struct Module {
    #[serde(default)]
    pub i: String,
    pub t: String,
    #[serde(default)]
    pub c: String,
    #[serde(default)]
    pub p: u8,
}

/// What the status bar shows for one terminal pane.
#[derive(Deserialize, Default, Clone, PartialEq, Debug)]
pub struct PaneUi {
    /// the folder (or repository) the pane works in
    #[serde(default)]
    pub dir: String,
    /// branch, changes, pull request ...
    #[serde(default)]
    pub l: Vec<Span>,
    #[serde(default)]
    pub r: Vec<Module>,
}

#[derive(Deserialize, Default, Clone, PartialEq, Debug)]
pub struct UiState {
    /// when the watcher wrote this (seconds since 1970); data much older than that is not shown
    #[serde(default)]
    pub at: f64,
    /// "nerd" or "plain": the host's choice ([ui] icons in config.ini) wins over the plugin's own
    /// configuration, so one setting covers both bars in every session
    #[serde(default)]
    pub icons: String,
    /// by terminal pane id
    #[serde(default)]
    pub panes: BTreeMap<String, PaneUi>,
    /// marks behind a tab's name, by tab position
    #[serde(default)]
    pub tabs: BTreeMap<String, Vec<Span>>,
    /// things that need attention somewhere in the session
    #[serde(default)]
    pub alerts: Vec<Span>,
}

impl UiState {
    pub fn parse(payload: &str) -> Option<UiState> {
        serde_json::from_str(payload).ok()
    }

    pub fn icons(&self, configured: Icons) -> Icons {
        match self.icons.as_str() {
            "nerd" => Icons::Nerd,
            "plain" => Icons::Plain,
            _ => configured,
        }
    }
}

/// How the bars get their data: the watcher writes a small file per session into the directory
/// zellij gives every plugin as `/tmp`, and a bar reads it on a timer while its tab is the one on
/// screen. Reading a file asks nothing of zellij. (The first version piped the data in with
/// `zellij pipe` every few seconds; every such call is a client that connects and leaves, and a
/// session with many busy panes froze under it.)
#[derive(Default)]
pub struct Feed {
    pub session: Option<String>,
    raw: String,
}

impl Feed {
    fn path(session: &str) -> String {
        let safe: String = session
            .chars()
            .map(|c| if c.is_ascii_alphanumeric() || "._-".contains(c) { c } else { '_' })
            .collect();
        format!("/tmp/zc-ui-{}.json", safe)
    }

    /// The session's state when the file changed since the last look; None otherwise. A file the
    /// watcher has not refreshed for 90 seconds counts as empty: the watcher is gone.
    pub fn poll(&mut self) -> Option<UiState> {
        let session = self.session.as_ref()?;
        let raw = std::fs::read_to_string(Feed::path(session)).unwrap_or_default();
        if raw == self.raw {
            return None;
        }
        self.raw = raw;
        let mut ui = UiState::parse(&self.raw).unwrap_or_default();
        let now = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs_f64())
            .unwrap_or(0.0);
        if now > 0.0 && ui.at > 0.0 && now - ui.at > 90.0 {
            ui = UiState {
                icons: ui.icons,
                ..Default::default()
            };
        }
        Some(ui)
    }

    /// Seconds between two looks of a bar that is on screen. Bars of other tabs keep no timer.
    pub const EVERY: f64 = 1.0;
}

/// Whether the tab a plugin pane sits in is the active one (true while that is not known yet).
pub fn on_screen(tabs: &[TabInfo], panes: &PaneManifest, plugin_id: u32) -> bool {
    let mine = panes
        .panes
        .iter()
        .find(|(_, list)| list.iter().any(|p| p.is_plugin && p.id == plugin_id))
        .map(|(tab, _)| *tab);
    match (mine, tabs.iter().find(|t| t.active)) {
        (Some(mine), Some(active)) => mine == active.position,
        _ => true,
    }
}

/// Asks zellij for a plugin's permissions, one plugin instance at a time.
///
/// zellij rewrites its permissions file (truncate, then write) every time a request is answered,
/// also when the answer came from that very file. A plugin that asks at that instant reads an
/// empty file and puts a permission question on screen; with two bars a tab and a few helpers a
/// session that starts with 17 tabs showed one in 1 start out of 4.
///
/// So the instances queue: whoever creates the lock file in the directory all plugins share
/// (zellij's temp directory, `/tmp` in here) waits a moment for the answer before it to be
/// written, asks, and removes the file. The request has to happen inside `load`: only then does
/// zellij keep the first ModeUpdate and TabUpdate for the plugin. The whole queue takes a few
/// milliseconds per instance; a lock nobody removes (a crash) is waited out and taken over.
pub fn request_permission_in_turn(permissions: &[PermissionType]) {
    use std::fs::{remove_file, OpenOptions};
    use std::io::ErrorKind;
    use std::thread::sleep;
    use std::time::{Duration, Instant};
    const LOCK: &str = "/tmp/zc-permission.lock";
    let started = Instant::now();
    let mut queued = true;
    loop {
        match OpenOptions::new().write(true).create_new(true).open(LOCK) {
            Ok(_) => break,
            Err(e) if e.kind() == ErrorKind::AlreadyExists => {
                if started.elapsed() > Duration::from_millis(1500) {
                    break; // left behind by something that died: take it over
                }
                sleep(Duration::from_millis(2));
            },
            Err(_) => {
                queued = false; // no shared directory here: ask right away, as zellij expects
                break;
            },
        }
    }
    if queued {
        sleep(Duration::from_millis(8)); // zellij writes the answer to the one before us
    }
    request_permission(permissions);
    if queued {
        let _ = remove_file(LOCK);
    }
}

/// The terminal pane the user is in: the focused floating pane while floating panes show,
/// the focused tiled pane otherwise. None when a plugin pane has the focus.
pub fn focused_terminal(tabs: &[TabInfo], panes: &PaneManifest) -> Option<u32> {
    let tab = tabs.iter().find(|t| t.active)?;
    let list = panes.panes.get(&tab.position)?;
    let focused = |floating: bool| {
        list.iter()
            .find(|p| p.is_focused && p.is_floating == floating && !p.is_suppressed)
    };
    let pane = if tab.are_floating_panes_visible {
        focused(true).or_else(|| focused(false))
    } else {
        focused(false)
    }?;
    if pane.is_plugin {
        None
    } else {
        Some(pane.id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_what_the_host_sends() {
        let ui = UiState::parse(
            r#"{"v":1,"panes":{"3":{"dir":"api","l":[{"t":"main","c":"blue","p":1},{"t":"+2","c":"green","p":4}],
                "r":[{"i":"M","t":"memory on","c":"magenta","p":2}]}},"tabs":{"0":[{"t":"!","c":"red"}]}}"#,
        )
        .unwrap();
        assert_eq!(ui.panes["3"].dir, "api");
        assert_eq!(ui.panes["3"].l[1].p, 4);
        assert_eq!(ui.panes["3"].r[0].t, "memory on");
        assert_eq!(ui.tabs["0"][0].c, "red");
        assert!(ui.alerts.is_empty());
    }

    #[test]
    fn unknown_fields_and_bad_json() {
        assert!(UiState::parse(r#"{"panes":{},"later":1}"#).is_some());
        assert!(UiState::parse("not json").is_none());
    }

    #[test]
    fn clip_keeps_the_width() {
        assert_eq!(clip("zellij-claude", 20), "zellij-claude");
        assert_eq!(clip("zellij-claude", 7), "zellij…");
        assert_eq!(clip("abc", 1), "…");
    }

    #[test]
    fn line_counts_cells_not_bytes() {
        let mut l = Line::new();
        l.push("←↓ ok", PaletteColor::EightBit(1), PaletteColor::EightBit(2), true);
        assert_eq!(l.len, 5);
        assert!(l.text.starts_with("\u{1b}[0;1;38;5;1;48;5;2m"));
    }
}
