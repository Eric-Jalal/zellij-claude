//! zc: the zellij-claude look of the one-line status bar, after NvChad's statusline.
//!
//! ```text
//!  NORMAL  api   main ↑2 +3 ~1   #128 ✓        Ctrl g lock  p pane  t tab …  │ Alt n new …   memory on
//!  PANE  n new  ←↓↑→ move  x close  u reopen  g git  m memory …                                 memory on
//! ```
//!
//! The mode is a coloured block, the focused pane's folder sits beside it, then what the host
//! knows about that pane (branch, changes, pull request: `zc_ui::PaneUi`). The key hints are flat
//! text. When the line is too narrow the least important pieces go first.
use std::collections::BTreeSet;
use zellij_tile::prelude::actions::Action;
use zellij_tile::prelude::*;

use zc_ui::{clip, Color, Icons, Line, PaneUi, Span, Theme};

use crate::first_line::KeyAction;
use crate::one_line_ui::{
    base_mode_locked_mode_indicators, base_mode_normal_mode_indicators, get_keys_and_hints,
};
use crate::{action_key, pipe_direct_key};

pub struct View<'a> {
    pub mode: &'a ModeInfo,
    pub tab: Option<&'a TabInfo>,
    pub pane: Option<&'a PaneUi>,
    pub alerts: &'a [Span],
    pub icons: Icons,
    pub cols: usize,
    pub base_locked: bool,
    /// a passing message (text copied ...) and whether it is an error
    pub toast: Option<(&'static str, bool)>,
}

struct Hint {
    keys: String,
    long: String,
    short: String,
}

/// Hints that share their modifier: `Ctrl g lock  p pane`.
#[derive(Default)]
struct Group {
    prefix: String,
    hints: Vec<Hint>,
}

#[derive(Clone, Copy, PartialEq)]
enum Detail {
    Long,
    Short,
    Keys,
}

fn mode_name(mode: InputMode) -> &'static str {
    match mode {
        InputMode::Normal => "NORMAL",
        InputMode::Locked => "LOCKED",
        InputMode::Pane => "PANE",
        InputMode::Tab => "TAB",
        InputMode::Resize => "RESIZE",
        InputMode::Move => "MOVE",
        InputMode::Scroll => "SCROLL",
        InputMode::EnterSearch | InputMode::Search => "SEARCH",
        InputMode::RenameTab => "RENAME TAB",
        InputMode::RenamePane => "RENAME PANE",
        InputMode::Session => "SESSION",
        InputMode::Tmux => "TMUX",
        InputMode::Prompt => "PROMPT",
    }
}

// ------------------------------------------------------------------ keys as text

fn common_modifiers(keys: &[KeyWithModifier]) -> BTreeSet<KeyModifier> {
    let mut keys = keys.iter();
    let mut common = match keys.next() {
        Some(key) => key.key_modifiers.clone(),
        None => return BTreeSet::new(),
    };
    for key in keys {
        common = common.intersection(&key.key_modifiers).cloned().collect();
    }
    common
}

fn modifiers_text(modifiers: &BTreeSet<KeyModifier>) -> String {
    modifiers.iter().map(|m| m.to_string()).collect::<Vec<_>>().join(" ")
}

fn bare_text(key: &BareKey) -> String {
    match key {
        BareKey::Enter => "Enter".to_string(),
        BareKey::Esc => "Esc".to_string(),
        BareKey::Tab => "Tab".to_string(),
        BareKey::Char(' ') => "Space".to_string(),
        other => other.to_string(),
    }
}

/// A key without the modifiers its group already names.
fn key_text(key: &KeyWithModifier, common: &BTreeSet<KeyModifier>) -> String {
    let own: BTreeSet<KeyModifier> = key.key_modifiers.difference(common).cloned().collect();
    if own.is_empty() {
        bare_text(&key.bare_key)
    } else {
        format!("{} {}", modifiers_text(&own), bare_text(&key.bare_key))
    }
}

/// Several keys for one hint: `←↓↑→` and `hjkl` stay together, others read `a|b`.
fn keys_text(keys: &[KeyWithModifier], common: &BTreeSet<KeyModifier>) -> String {
    let texts: Vec<String> = keys.iter().map(|k| key_text(k, common)).collect();
    let joined = texts.concat();
    match joined.as_str() {
        "hjkl" | "HJKL" | "←↓↑→" | "←→" | "↓↑" | "[]" => joined,
        _ => texts.join("|"),
    }
}

// ------------------------------------------------------------------ which hints

/// The keys that lead into the other modes (or, in locked mode, out of it).
fn mode_group(v: &View) -> Group {
    let map = if v.base_locked {
        base_mode_locked_mode_indicators(v.mode)
    } else {
        base_mode_normal_mode_indicators(v.mode)
    };
    let shortcuts = match map.get(&v.mode.mode) {
        Some(shortcuts) => shortcuts,
        None => return Group::default(),
    };
    let keys: Vec<KeyWithModifier> = shortcuts.iter().filter_map(|s| s.key.clone()).collect();
    let common = common_modifiers(&keys);
    let locked = v.mode.mode == InputMode::Locked;
    let hints = shortcuts
        .iter()
        .filter_map(|s| {
            let key = s.key.as_ref()?;
            let label = match s.action {
                KeyAction::Lock | KeyAction::Unlock if locked => "unlock".to_string(),
                KeyAction::Lock | KeyAction::Unlock => "lock".to_string(),
                _ => s.full_text().to_lowercase(),
            };
            Some(Hint {
                keys: key_text(key, &common),
                long: label.clone(),
                short: label,
            })
        })
        .collect();
    Group {
        prefix: modifiers_text(&common),
        hints,
    }
}

/// The direct keys of normal mode: new pane, focus, floating, and zellij-claude's own.
fn quick_group(v: &View, with_focus: bool) -> Group {
    let binds = v.mode.get_mode_keybinds();
    let prefer = |keys: Vec<KeyWithModifier>, wanted: BareKey| -> Option<KeyWithModifier> {
        keys.iter()
            .find(|k| k.bare_key == wanted)
            .or_else(|| keys.first())
            .cloned()
    };
    let mut found: Vec<(Vec<KeyWithModifier>, &str, &str)> = vec![];
    if let Some(key) = prefer(
        action_key(&binds, &[Action::NewPane(None, None, false)]),
        BareKey::Char('n'),
    ) {
        found.push((vec![key], "new pane", "new"));
    }
    let several_panes = v
        .tab
        .map(|t| t.selectable_tiled_panes_count > 1 || t.selectable_floating_panes_count > 1)
        .unwrap_or(false);
    if with_focus && several_panes {
        let arrows = [
            (Action::MoveFocusOrTab(Direction::Left), BareKey::Left),
            (Action::MoveFocus(Direction::Down), BareKey::Down),
            (Action::MoveFocus(Direction::Up), BareKey::Up),
            (Action::MoveFocusOrTab(Direction::Right), BareKey::Right),
        ];
        let keys: Vec<KeyWithModifier> = arrows
            .iter()
            .filter_map(|(action, wanted)| prefer(action_key(&binds, &[action.clone()]), *wanted))
            .collect();
        if keys.len() == arrows.len() {
            found.push((keys, "focus", "focus"));
        }
    }
    if let Some(key) = prefer(
        action_key(&binds, &[Action::ToggleFloatingPanes]),
        BareKey::Char('f'),
    ) {
        found.push((vec![key], "floating", "float"));
    }
    for (letter, long) in [('u', "reopen"), ('g', "git")] {
        let keys = pipe_direct_key(&binds, letter);
        if !keys.is_empty() {
            found.push((keys, long, long));
        }
    }
    let all: Vec<KeyWithModifier> = found.iter().flat_map(|(keys, _, _)| keys.clone()).collect();
    let common = common_modifiers(&all);
    Group {
        prefix: modifiers_text(&common),
        hints: found
            .iter()
            .map(|(keys, long, short)| Hint {
                keys: keys_text(keys, &common),
                long: long.to_string(),
                short: short.to_string(),
            })
            .collect(),
    }
}

/// The keys of the mode the user is in (pane, tab, resize ...).
fn in_mode_group(v: &View) -> Group {
    let none = BTreeSet::new();
    Group {
        prefix: String::new(),
        hints: get_keys_and_hints(v.mode)
            .into_iter()
            .filter(|(_, _, keys)| !keys.is_empty())
            .map(|(long, short, keys)| Hint {
                keys: keys_text(&keys, &none),
                long: long.to_lowercase(),
                short: short.to_lowercase(),
            })
            .collect(),
    }
}

// ------------------------------------------------------------------ painting

struct Paint<'a> {
    theme: &'a Theme,
    key: Color,
    label: Color,
}

fn paint_group(group: &Group, detail: Detail, limit: usize, p: &Paint) -> Line {
    let (theme, bar) = (p.theme, p.theme.bar);
    let mut line = Line::new();
    if group.hints.is_empty() {
        return line;
    }
    if !group.prefix.is_empty() {
        line.push(&group.prefix, theme.fg, bar, true);
        line.push(" ", bar, bar, false);
    }
    let gap = if detail == Detail::Keys { " " } else { "  " };
    for (i, hint) in group.hints.iter().enumerate() {
        let label = match detail {
            Detail::Long => hint.long.as_str(),
            Detail::Short => hint.short.as_str(),
            Detail::Keys => "",
        };
        let mut piece = Line::new();
        if i > 0 {
            piece.push(gap, bar, bar, false);
        }
        piece.push(&hint.keys, p.key, bar, true);
        if !label.is_empty() {
            piece.push(" ", bar, bar, false);
            piece.push(label, p.label, bar, false);
        }
        if line.len + piece.len > limit {
            // out of room: say that there is more
            if line.len + 2 <= limit {
                line.push(" …", theme.dim, bar, false);
            }
            break;
        }
        line.add(&piece);
    }
    line
}

fn join_groups(groups: &[Line], theme: &Theme) -> Line {
    let mut line = Line::new();
    for group in groups.iter().filter(|g| g.len > 0) {
        if line.len > 0 {
            line.push("  │  ", theme.dim, theme.bar, false);
        }
        line.add(group);
    }
    line
}

/// ` NORMAL ` and, beside it, the folder of the focused pane.
fn mode_block(v: &View, theme: &Theme, dir: Option<&str>) -> Line {
    let colour = theme.mode(v.mode.mode);
    let mut line = Line::new();
    let icon = v.icons.mode(v.mode.mode);
    let text = if icon.is_empty() {
        format!(" {} ", mode_name(v.mode.mode))
    } else {
        format!(" {} {} ", icon, mode_name(v.mode.mode))
    };
    line.push(&text, theme.bar, colour, true);
    match dir {
        Some(dir) => {
            line.push(v.icons.close(), colour, theme.raised, false);
            let folder = v.icons.folder();
            let text = if folder.is_empty() {
                format!(" {} ", dir)
            } else {
                format!(" {} {} ", folder, dir)
            };
            line.push(&text, theme.fg, theme.raised, false);
            line.push(v.icons.close(), theme.raised, theme.bar, false);
        },
        None => {
            line.push(v.icons.close(), colour, theme.bar, false);
        },
    }
    line
}

fn span_line(span: &Span, theme: &Theme) -> Line {
    let mut line = Line::new();
    line.push(" ", theme.bar, theme.bar, false);
    line.push(&span.t, theme.role(&span.c), theme.bar, span.b);
    line
}

fn module_line(icon: &str, text: &str, colour: Color, v: &View, theme: &Theme) -> Line {
    let mut line = Line::new();
    if icon.is_empty() {
        line.push(" ", theme.bar, theme.bar, false);
        line.push(&format!(" {} ", text), colour, theme.raised, false);
        return line;
    }
    line.push(v.icons.open(), colour, theme.bar, false);
    line.push(&format!(" {} ", icon), theme.bar, colour, false);
    line.push(&format!(" {} ", text), theme.fg, theme.raised, false);
    line
}

/// One removable piece of the base line.
struct Piece {
    line: Line,
    priority: u8,
    kind: Kind,
}

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Dir,
    Left,
    Right,
}

fn priority(p: u8) -> u8 {
    if p == 0 {
        5
    } else {
        p
    }
}

fn pieces(v: &View, theme: &Theme) -> Vec<Piece> {
    let mut out = vec![];
    if let Some(pane) = v.pane {
        if !pane.dir.is_empty() {
            out.push(Piece {
                line: Line::new(), // painted with the mode block
                priority: 2,
                kind: Kind::Dir,
            });
        }
        for span in &pane.l {
            out.push(Piece {
                line: span_line(span, theme),
                priority: priority(span.p),
                kind: Kind::Left,
            });
        }
    }
    for span in v.alerts {
        out.push(Piece {
            line: span_line(span, theme),
            priority: priority(span.p),
            kind: Kind::Right,
        });
    }
    if let Some(pane) = v.pane {
        for module in &pane.r {
            out.push(Piece {
                line: module_line(&module.i, &module.t, theme.role(&module.c), v, theme),
                priority: priority(module.p),
                kind: Kind::Right,
            });
        }
    }
    out
}

/// Puts the line together from the pieces that are kept; None when it does not fit.
fn assemble(v: &View, theme: &Theme, kept: &[&Piece], hints: &Line) -> Option<Line> {
    let dir = kept
        .iter()
        .any(|p| p.kind == Kind::Dir)
        .then(|| v.pane.map(|p| clip(&p.dir, 28)))
        .flatten();
    let mut left = mode_block(v, theme, dir.as_deref());
    for piece in kept.iter().filter(|p| p.kind == Kind::Left) {
        left.add(&piece.line);
    }
    let mut right = Line::new();
    right.add(hints);
    let extras: Vec<&&Piece> = kept.iter().filter(|p| p.kind == Kind::Right).collect();
    if hints.len > 0 && !extras.is_empty() {
        right.push(" ", theme.bar, theme.bar, false);
    }
    for piece in extras {
        right.add(&piece.line);
    }
    let gap = if right.len > 0 { 2 } else { 0 };
    if left.len + gap + right.len > v.cols {
        return None;
    }
    let mut line = left;
    let pad = v.cols - line.len - right.len;
    line.pad(pad, theme.bar);
    line.add(&right);
    Some(line)
}

/// Normal and locked mode: mode, folder, the pane's data, the mode keys, the modules.
fn base_line(v: &View, theme: &Theme) -> Line {
    let paint = Paint {
        theme,
        key: theme.mode(v.mode.mode),
        label: theme.dim,
    };
    let modes = mode_group(v);
    let wide = usize::MAX;
    let modes_long = paint_group(&modes, Detail::Long, wide, &paint);
    let with_quick = |detail: Detail, with_focus: bool| {
        if v.mode.mode != InputMode::Normal {
            return modes_long.clone();
        }
        join_groups(
            &[
                modes_long.clone(),
                paint_group(&quick_group(v, with_focus), detail, wide, &paint),
            ],
            theme,
        )
    };
    let hints = [
        with_quick(Detail::Long, true),                  // 0: everything
        with_quick(Detail::Short, false),                // 1: short labels, no focus keys
        modes_long.clone(),                              // 2: the mode keys alone
        paint_group(&modes, Detail::Keys, wide, &paint), // 3: only their letters
        Line::new(),                                     // 4: none
    ];
    let all = pieces(v, theme);
    // What gives way first when the line is too narrow: (keep pieces up to this priority, hints).
    // The pane's fine detail goes before the direct keys, those before the pull request.
    let plan: [(u8, usize); 16] = [
        (9, 0), (9, 1), (4, 0), (4, 1), (3, 1), (2, 1), (9, 2), (3, 2),
        (2, 2), (9, 3), (3, 3), (2, 3), (1, 1), (1, 2), (1, 3), (1, 4),
    ];
    for (threshold, variant) in plan {
        let kept: Vec<&Piece> = all.iter().filter(|p| p.priority <= threshold).collect();
        if let Some(line) = assemble(v, theme, &kept, &hints[variant]) {
            return line;
        }
    }
    // not even the must-haves fit: the mode alone, as much of it as there is room for
    if let Some(line) = assemble(v, theme, &[], &Line::new()) {
        return line;
    }
    let mut line = Line::new();
    line.push(
        &clip(&format!(" {} ", mode_name(v.mode.mode)), v.cols),
        theme.bar,
        theme.mode(v.mode.mode),
        true,
    );
    line
}

/// Any other mode: the mode and its keys; the modules stay when there is room.
fn in_mode_line(v: &View, theme: &Theme) -> Line {
    let paint = Paint {
        theme,
        key: theme.mode(v.mode.mode),
        label: theme.fg,
    };
    let mut line = mode_block(v, theme, None);
    line.push(" ", theme.bar, theme.bar, false);
    let group = in_mode_group(v);
    let room = v.cols.saturating_sub(line.len);
    let mut right = Line::new();
    for piece in pieces(v, theme)
        .iter()
        .filter(|p| p.kind == Kind::Right && p.priority <= 3)
    {
        right.add(&piece.line);
    }
    let paint_hints = |detail: Detail| paint_group(&group, detail, usize::MAX, &paint);
    // the long labels with the modules, else the short ones with them, else without the modules;
    // when even that is too wide: as many short ones as fit
    let with_right = right.len + 2;
    let choice = [
        (Detail::Long, with_right),
        (Detail::Short, with_right),
        (Detail::Long, 0),
        (Detail::Short, 0),
    ]
    .iter()
    .map(|(detail, reserved)| (paint_hints(*detail), *reserved))
    .find(|(hints, reserved)| hints.len + reserved <= room);
    match choice {
        Some((hints, reserved)) => {
            line.add(&hints);
            if reserved > 0 {
                let pad = v.cols - line.len - right.len;
                line.pad(pad, theme.bar);
                line.add(&right);
            }
        },
        None => {
            line.add(&paint_group(&group, Detail::Short, room, &paint));
        },
    }
    line
}

fn toast_line(v: &View, theme: &Theme, message: &str, is_error: bool) -> Line {
    let mut line = mode_block(v, theme, None);
    let colour = if is_error { theme.red } else { theme.green };
    line.push(" ", theme.bar, theme.bar, false);
    line.push(
        &clip(message, v.cols.saturating_sub(line.len)),
        colour,
        theme.bar,
        true,
    );
    line
}

pub fn render(v: &View, theme: &Theme) -> Line {
    if let Some((message, is_error)) = v.toast {
        return toast_line(v, theme, message, is_error);
    }
    match v.mode.mode {
        InputMode::Normal | InputMode::Locked => base_line(v, theme),
        _ => in_mode_line(v, theme),
    }
}
