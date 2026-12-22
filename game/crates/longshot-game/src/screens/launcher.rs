//! The start menu as it looks ([`crate::start_menu`]): the title's picture, and over its dark left side the people who
//! play, what to do, the letters of a name and a few settings. Drawn on one Canvas in the virtual pixels of a 1920 x
//! 1080 screen, in colours of its own, those of the picture: no theme of the options menu changes it, and it needs
//! nothing of the game's files, which nothing has read yet.
//!
//! The tree is built again whole when what it shows changed ([`View`]), as the start-up screen's is
//! (`crate::screens::startup`), and gone once the menu is over.

use std::collections::HashMap;
use std::fmt::Write as _;
use std::sync::Arc;

use api::json::string as js;
use game_ui::core::Msg;
use game_ui::ops::{Change, Surface};
use game_ui::shadow::{Grants, Shadow};
use game_ui::text::{Measurer, TextStyle};

use crate::people::NAME_MAX;
use crate::start_menu::logic::{
    self, COLUMNS, DELETE, DONE, Item, KEYS_ROW, Kind, LETTERS, MAIN_ROWS, NAME, PLAY, Page, QUIT, SETTINGS, SHIFT, SPACE,
    SWITCH_2, Typing,
};

/// The engine tree's id.
pub const ID: &str = "engine:start-menu";
/// Its UI serial (past any mod's, beside the engine's other screens').
pub const SERIAL: u32 = api::services::ui::SERIAL_BIT | 0x7fff_ff03;
/// The picture's reserved image id.
const ART_ID: u32 = 0x7fff_ff03;
const ART_SRC: &str = "start-menu.png";

/// A picture's pixels.
#[derive(Debug, Clone)]
pub struct Art {
    /// Its width.
    pub width: u32,
    /// Its height.
    pub height: u32,
    /// Its pixels, RGBA.
    pub rgba: Arc<[u8]>,
}

/// A person, as their card shows them.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Person {
    /// Their name, or what they are called without one.
    pub name: String,
    /// They have one.
    pub named: bool,
    /// How many saves.
    pub saves: usize,
    /// When they last played ("2 hours ago"), empty when they never did.
    pub ago: String,
}

/// A rectangle: left, top, width, height.
pub type Rect = [f32; 4];

/// What the menu shows.
#[derive(Debug, Clone, PartialEq, Default)]
pub struct View {
    /// The page.
    pub page: Page,
    /// The people, the first at 0.
    pub people: Vec<Person>,
    /// Who is chosen, from 0.
    pub person: usize,
    /// The main page's row.
    pub row: usize,
    /// The question's answer in focus is yes.
    pub yes: bool,
    /// The name being typed.
    pub typing: Typing,
    /// The settings' values, by [`logic::rows`].
    pub values: Vec<i64>,
    /// Those values as the page writes them.
    pub words: Vec<String>,
    /// The settings page's row.
    pub setting: usize,
    /// How far the settings are scrolled, virtual px.
    pub scroll: f32,
    /// Where the focus is drawn: on its way to [`focus`].
    pub focus: Rect,
    /// The right face button confirms (the Switch's layouts).
    pub east: bool,
    /// The seconds until the game starts by itself, when it says so.
    pub count: Option<u32>,
    /// The menu is over and the game is loading.
    pub loading: bool,
    /// The black over it all, 0 to 255.
    pub fade: u8,
}

// ---- where things are, virtual px of 1920 x 1080 ----

const LEFT: f32 = 112.0;
const WIDTH: f32 = 768.0;
const CARD: (f32, f32) = (180.0, 196.0);
const CARD_GAP: f32 = 16.0;
const CARDS_TOP: f32 = 206.0;
const ROWS_TOP: f32 = 494.0;
const ROW: f32 = 78.0;
const ROW_GAP: f32 = 10.0;
const ROWS_WIDTH: f32 = 560.0;
const KEY_PITCH: f32 = 76.8;
const KEY: f32 = 70.0;
const KEYS_TOP: f32 = 404.0;
const LIST_TOP: f32 = 190.0;
/// The settings' window, high.
pub const LIST_HEIGHT: f32 = 648.0;
const LIST_ROW: f32 = 58.0;
const LIST_GROUP: f32 = 54.0;
const HINTS_Y: f32 = 1010.0;

/// The settings' items' tops and heights in their list, by [`logic::ITEMS`].
fn list_places() -> Vec<(f32, f32)> {
    let mut y = 0.0;
    logic::ITEMS
        .iter()
        .map(|i| {
            let h = if matches!(i, Item::Group(_)) { LIST_GROUP } else { LIST_ROW };
            let at = (y, h);
            y += h;
            at
        })
        .collect()
}

/// The list's whole height.
fn list_height() -> f32 {
    list_places().last().map_or(0.0, |(y, h)| y + h)
}

/// The first item's top at or below `y`, so that the window begins at a whole item; the list's end is reached with the
/// last one of them.
fn item_top(y: f32) -> f32 {
    let end = list_height() - LIST_HEIGHT;
    list_places().into_iter().map(|(top, _)| top).find(|top| *top >= y.min(end) - 0.01).unwrap_or(0.0)
}

/// The place of the settings' row `setting` in the list: its top and its height, with the heading right above it.
#[must_use]
pub fn row_place(setting: usize) -> (f32, f32) {
    let places = list_places();
    let mut rows = 0;
    for (i, item) in logic::ITEMS.iter().enumerate() {
        if matches!(item, Item::Row(_)) {
            if rows == setting {
                let (y, h) = places.get(i).copied().unwrap_or_default();
                let above = i.checked_sub(1).filter(|g| matches!(logic::ITEMS.get(*g), Some(Item::Group(_))));
                return above.and_then(|g| places.get(g)).map_or((y, h), |(gy, _)| (*gy, y + h - gy));
            }
            rows += 1;
        }
    }
    (0.0, LIST_ROW)
}

/// How far the list is scrolled for the row `setting` to be in the window, from `scroll`.
#[must_use]
pub fn scrolled(setting: usize, scroll: f32) -> f32 {
    let (y, h) = row_place(setting);
    if y < scroll {
        item_top(y)
    } else if y + h > scroll + LIST_HEIGHT {
        item_top(y + h - LIST_HEIGHT)
    } else {
        scroll
    }
}

fn card(person: usize) -> Rect {
    #[allow(clippy::cast_precision_loss, reason = "one of four")]
    let x = LEFT + (CARD.0 + CARD_GAP) * person as f32;
    [x, CARDS_TOP, CARD.0, CARD.1]
}

fn main_row(row: usize) -> Rect {
    #[allow(clippy::cast_precision_loss, reason = "one of four")]
    let y = ROWS_TOP + (ROW + ROW_GAP) * row as f32;
    [LEFT, y, ROWS_WIDTH, ROW]
}

/// A question's answers, under it: in the main page's rows' place, or right under a page's heading.
fn answer(page: Page, yes: bool) -> Rect {
    let [x, y, w, h] = main_row(usize::from(yes) + 1);
    [x, if page == Page::Reset { y - 260.0 } else { y }, w, h]
}

/// A key's place: a letter's, or the last row's key at that column.
fn key(row: usize, column: usize) -> Rect {
    #[allow(clippy::cast_precision_loss, reason = "a small grid")]
    let at = |c: usize, r: usize| (LEFT + KEY_PITCH * c as f32, KEYS_TOP + KEY_PITCH * r as f32);
    if row < KEYS_ROW {
        let (x, y) = at(column, row);
        return [x, y, KEY, KEY];
    }
    let k = logic::last_row_key(column);
    let (x, y) = at(k.start, KEYS_ROW);
    let (end, _) = at(k.end, KEYS_ROW);
    [x, y + 8.0, end - x - (KEY_PITCH - KEY), KEY]
}

/// Where the focus belongs in `v`.
#[must_use]
pub fn focus(v: &View) -> Rect {
    match v.page {
        Page::Main => main_row(v.row),
        Page::Quit | Page::Reset => answer(v.page, v.yes),
        Page::Name => key(v.typing.at.0, v.typing.at.1),
        Page::Settings => {
            let places = list_places();
            let mut rows = 0;
            for (i, item) in logic::ITEMS.iter().enumerate() {
                if matches!(item, Item::Row(_)) {
                    if rows == v.setting {
                        let (y, h) = places.get(i).copied().unwrap_or_default();
                        return [LEFT, y, WIDTH, h - 4.0];
                    }
                    rows += 1;
                }
            }
            [LEFT, 0.0, WIDTH, LIST_ROW]
        }
    }
}

// ---- the colours, the picture's ----

const INK: &str = "#eef0fb";
const MUTED: &str = "#b3a8ca";
const DIM: &str = "#8a7fa3";
const PANEL: &str = "#271a36";
const PANEL_LINE: &str = "#3f2f56";
const PANEL_CHOSEN: &str = "#4b3170";
const KEY_WIDE: &str = "#352547";
const KEY_DONE: &str = "#33427d";
const SIGN: &str = "#2b1d3d";
const SIGN_LINE: &str = "#6a5a86";
const TRACK: &str = "#46365e";
const FOCUS: &str = "#e4e7f6";
const FOCUS_INK: &str = "#1c1128";
const FOCUS_MUTED: &str = "#5b4f70";
const PINK: &str = "#e85ab4";
const BLUE: &str = "#5b7fe0";
const GROUND: &str = "#140b1b";
/// Each person's own, behind their first letter.
const FACES: [&str; 4] = ["#7b5cd6", "#cf4f96", "#3c86cf", "#2f9d81"];

// ---- the drawing ----

/// A controller's button as the hints show it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Glyph {
    Cross,
    Circle,
    Square,
    Triangle,
    Ways,
    Text(&'static str),
}

/// How a text stands at its place.
#[derive(Debug, Clone, Copy)]
enum At {
    Start,
    Middle,
    End,
}

/// How wide a text is, virtual px: its letters, its size, bold.
pub type Wide<'a> = &'a mut dyn FnMut(&str, f32, bool) -> f32;

/// The Canvas's commands as they are written.
struct Ink<'a> {
    out: String,
    wide: Wide<'a>,
}

impl Ink<'_> {
    fn push(&mut self, cmd: std::fmt::Arguments<'_>) {
        if !self.out.is_empty() {
            self.out.push(',');
        }
        let _ = self.out.write_fmt(cmd);
    }

    fn rect(&mut self, [x, y, w, h]: Rect, fill: &str, line: Option<(&str, f32)>, radius: f32) {
        let (stroke, width) = line.map_or(("null".to_owned(), 0.0), |(c, w)| (js(c), w));
        let fill = if fill.is_empty() { "null".to_owned() } else { js(fill) };
        self.push(format_args!(
            "[\"rect\",{x:.2},{y:.2},{:.2},{:.2},{fill},{stroke},{width:.2},{radius:.2}]",
            w.max(0.0),
            h.max(0.0)
        ));
    }

    /// `t` with its middle at `y`.
    fn text(&mut self, x: f32, y: f32, t: &str, color: &str, size: f32, at: At, bold: bool) {
        let at = match at {
            At::Start => "start",
            At::Middle => "center",
            At::End => "end",
        };
        self.push(format_args!(
            "[\"text\",{x:.2},{:.2},{},{},{size:.2},\"{at}\",{bold},null,\"ui\"]",
            y - size * TEXT_MIDDLE,
            js(t),
            js(color)
        ));
    }

    fn circle(&mut self, x: f32, y: f32, r: f32, fill: Option<&str>, line: Option<(&str, f32)>) {
        let fill = fill.map_or("null".to_owned(), js);
        let (stroke, width) = line.map_or(("null".to_owned(), 0.0), |(c, w)| (js(c), w));
        self.push(format_args!("[\"circle\",{x:.2},{y:.2},{r:.2},{fill},{stroke},{width:.2}]"));
    }

    fn line(&mut self, a: [f32; 2], b: [f32; 2], color: &str, width: f32) {
        self.push(format_args!(
            "[\"line\",{:.2},{:.2},{:.2},{:.2},{},{width:.2}]",
            a[0],
            a[1],
            b[0],
            b[1],
            js(color)
        ));
    }

    fn shape(&mut self, points: &[[f32; 2]], fill: Option<&str>, line: Option<(&str, f32)>) {
        let mut p = String::new();
        for (i, [x, y]) in points.iter().enumerate() {
            let _ = write!(p, "{}{x:.2},{y:.2}", if i == 0 { "" } else { "," });
        }
        let fill = fill.map_or("null".to_owned(), js);
        let (stroke, width) = line.map_or(("null".to_owned(), 0.0), |(c, w)| (js(c), w));
        self.push(format_args!("[\"path\",[{p}],{fill},{stroke},{width:.2},true,null]"));
    }

    /// A button's sign with its middle at (`x`, `y`): how wide it is.
    fn glyph(&mut self, x: f32, y: f32, g: Glyph) -> f32 {
        const R: f32 = 17.0;
        let disc = |s: &mut Self| s.circle(x + R, y, R, Some(SIGN), Some((SIGN_LINE, 1.5)));
        match g {
            Glyph::Cross => {
                disc(self);
                let (cx, d) = (x + R, 6.6);
                self.line([cx - d, y - d], [cx + d, y + d], "#8fb0ff", 3.0);
                self.line([cx - d, y + d], [cx + d, y - d], "#8fb0ff", 3.0);
            }
            Glyph::Circle => {
                disc(self);
                self.circle(x + R, y, 7.6, None, Some(("#ff8b95", 3.0)));
            }
            Glyph::Square => {
                disc(self);
                self.rect([x + R - 6.8, y - 6.8, 13.6, 13.6], "", Some(("#ee9ad8", 3.0)), 0.0);
            }
            Glyph::Triangle => {
                disc(self);
                let cx = x + R;
                self.shape(&[[cx, y - 8.8], [cx + 8.2, y + 5.4], [cx - 8.2, y + 5.4]], None, Some(("#66d9b8", 3.0)));
            }
            Glyph::Ways => {
                disc(self);
                let cx = x + R;
                self.shape(&[[cx - 10.5, y], [cx - 4.0, y - 5.2], [cx - 4.0, y + 5.2]], Some(INK), None);
                self.shape(&[[cx + 10.5, y], [cx + 4.0, y - 5.2], [cx + 4.0, y + 5.2]], Some(INK), None);
            }
            Glyph::Text(t) => {
                let w = self.glyph_wide(g);
                self.rect([x, y - 14.0, w, 28.0], SIGN, Some((SIGN_LINE, 1.5)), 9.0);
                self.text(x + w / 2.0, y, t, INK, 16.0, At::Middle, true);
            }
        }
        self.glyph_wide(g)
    }

    /// How wide a button's sign is.
    fn glyph_wide(&mut self, g: Glyph) -> f32 {
        match g {
            Glyph::Text(t) => (self.wide)(t, 16.0, true) + 24.0,
            _ => 34.0,
        }
    }

    /// `t` at the size `size`, or smaller where it is wider than `most`: the size.
    fn fitted(&mut self, t: &str, size: f32, bold: bool, most: f32) -> f32 {
        let w = (self.wide)(t, size, bold);
        if w > most { (size * most / w).max(8.0) } else { size }
    }

    /// A row's ground.
    fn panel(&mut self, r: Rect, radius: f32) {
        self.rect(r, PANEL, Some((PANEL_LINE, 1.5)), radius);
    }
}

/// Where a line of text's middle is below its top, as a share of its size.
const TEXT_MIDDLE: f32 = 0.66;

fn confirm_glyph(east: bool) -> Glyph {
    if east { Glyph::Circle } else { Glyph::Cross }
}

fn back_glyph(east: bool) -> Glyph {
    if east { Glyph::Cross } else { Glyph::Circle }
}

/// The hints along the bottom: each a button's sign and what it does here.
fn hints(k: &mut Ink<'_>, all: &[(Glyph, &str)]) {
    let mut x = LEFT;
    for (g, t) in all {
        x += k.glyph(x, HINTS_Y, *g) + 10.0;
        k.text(x, HINTS_Y, t, MUTED, 21.0, At::Start, false);
        x += (k.wide)(t, 21.0, false) + 32.0;
    }
}

fn heading(k: &mut Ink<'_>, title: &str, under: &str) {
    k.text(LEFT, 106.0, title, INK, 50.0, At::Start, true);
    k.text(LEFT + 2.0, 156.0, under, MUTED, 23.0, At::Start, false);
}

/// The focus under what it is on.
fn focus_box(k: &mut Ink<'_>, r: Rect, radius: f32) {
    k.rect(r, FOCUS, None, radius);
}

/// Whether the focus, as drawn, is on `r`: over its middle. What is there is written dark, on the focus's white, and after
/// it; everything else before it. What the focus is on its way to stays light until it comes: never dark on dark.
fn lit(focus: Rect, r: Rect) -> bool {
    let within = |from: f32, wide: f32, middle: f32| (from..=from + wide).contains(&middle);
    within(focus[0], focus[2], r[0] + r[2] / 2.0) && within(focus[1], focus[3], r[1] + r[3] / 2.0)
}

fn cards(k: &mut Ink<'_>, v: &View) {
    for (i, p) in v.people.iter().enumerate().take(FACES.len()) {
        let r = card(i);
        let [x, y, w, h] = r;
        let chosen = i == v.person;
        if chosen {
            k.rect([x - 5.0, y - 5.0, w + 10.0, h + 10.0], "#e85ab433", None, 23.0);
            k.rect(r, PANEL_CHOSEN, Some((PINK, 3.0)), 18.0);
        } else {
            k.panel(r, 18.0);
        }
        let cx = x + w / 2.0;
        k.circle(cx, y + 66.0, 41.0, Some(if chosen || p.saves > 0 || p.named { FACES[i] } else { "#46365e" }), None);
        let letter: String = if p.named {
            p.name.chars().take(1).flat_map(char::to_uppercase).collect()
        } else {
            (i + 1).to_string()
        };
        k.text(cx, y + 66.0, &letter, "#ffffff", 42.0, At::Middle, true);
        let size = k.fitted(&p.name, 25.0, true, w - 20.0);
        k.text(cx, y + 134.0, &p.name, if chosen { "#ffffff" } else { INK }, size, At::Middle, true);
        let saves = match p.saves {
            0 => "New".to_owned(),
            1 => "1 save".to_owned(),
            n => format!("{n} saves"),
        };
        k.text(cx, y + 166.0, &saves, if chosen { "#d9c9f2" } else { MUTED }, 19.0, At::Middle, false);
    }
}

fn main_page(k: &mut Ink<'_>, v: &View) {
    let person = v.people.get(v.person).cloned().unwrap_or_default();
    heading(k, "Who\u{2019}s playing?", "Everyone has their own saves.");
    cards(k, v);
    let about = if person.saves == 0 {
        format!("{} starts a new game.", person.name)
    } else {
        format!("{} last played {}.", person.name, person.ago)
    };
    k.text(LEFT + 2.0, 446.0, &about, MUTED, 23.0, At::Start, false);
    if v.page == Page::Quit {
        question(k, v, "Quit to the PS5\u{2019}s home screen?", "Stay", "Quit");
        return;
    }
    let rows = |k: &mut Ink<'_>, on: bool| {
        for row in (0..MAIN_ROWS).filter(|row| lit(v.focus, main_row(*row)) == on) {
            let [x, y, w, h] = main_row(row);
            let ink = if on { FOCUS_INK } else { INK };
            let label = match row {
                PLAY => format!("Play as {}", person.name),
                NAME if person.named => "Change name".to_owned(),
                NAME => "Give a name".to_owned(),
                SETTINGS => "Settings".to_owned(),
                _ => "Quit".to_owned(),
            };
            debug_assert!(row <= QUIT);
            let mid = y + h / 2.0;
            if !on {
                k.panel([x, y, w, h], 16.0);
            }
            let bold = row == PLAY || on;
            let size = k.fitted(&label, 31.0, bold, w - 170.0);
            k.text(x + 30.0, mid, &label, ink, size, At::Start, bold);
            // (its own button, from any row)
            let g = match row {
                PLAY => Some(Glyph::Text("OPTIONS")),
                NAME => Some(Glyph::Square),
                SETTINGS => Some(Glyph::Triangle),
                _ => None,
            };
            if let Some(g) = g {
                let gw = k.glyph_wide(g);
                k.glyph(x + w - 26.0 - gw, mid, g);
            }
        }
    };
    rows(k, false);
    focus_box(k, v.focus, 16.0);
    rows(k, true);
    let mut all = vec![(confirm_glyph(v.east), "Select"), (Glyph::Ways, "Change person")];
    if v.row != PLAY {
        all.push((Glyph::Text("OPTIONS"), "Play"));
    }
    hints(k, &all);
    if let Some(n) = v.count {
        let t = format!("Starts by itself in {n}. Press any button to stay here.");
        k.text(LEFT + 2.0, ROWS_TOP + 4.0 * (ROW + ROW_GAP) + 22.0, &t, PINK, 23.0, At::Start, true);
    }
}

fn question(k: &mut Ink<'_>, v: &View, ask: &str, no: &str, yes: &str) {
    let [x, y, _, h] = answer(v.page, false);
    k.text(x + 2.0, y - ROW_GAP - h / 2.0, ask, INK, 32.0, At::Start, true);
    let answers = |k: &mut Ink<'_>, on: bool| {
        for (is_yes, label) in [(false, no), (true, yes)] {
            let r = answer(v.page, is_yes);
            if lit(v.focus, r) != on {
                continue;
            }
            if !on {
                k.panel(r, 16.0);
            }
            let ink = if on { FOCUS_INK } else { INK };
            k.text(r[0] + 30.0, r[1] + r[3] / 2.0, label, ink, 31.0, At::Start, on);
        }
    };
    answers(k, false);
    focus_box(k, v.focus, 16.0);
    answers(k, true);
    hints(k, &[(confirm_glyph(v.east), "Select"), (back_glyph(v.east), "Back")]);
}

fn name_page(k: &mut Ink<'_>, v: &View) {
    let person = v.people.get(v.person).cloned().unwrap_or_default();
    let under = if person.named { "It is shown here; the saves stay the same." } else { "So everyone finds their own saves." };
    heading(k, if person.named { "Change name" } else { "What\u{2019}s your name?" }, under);
    // (the field: its letters each in a place of its own, so the caret stands right after the last)
    let field = [LEFT, 214.0, WIDTH - 6.8, 112.0];
    k.rect(field, "#0f0817", Some((BLUE, 2.5)), 18.0);
    let n = v.typing.text.chars().count();
    #[allow(clippy::cast_precision_loss, reason = "a short name")]
    let slot = |i: usize| field[0] + 46.0 + 56.0 * i as f32;
    for i in 0..NAME_MAX {
        let x = slot(i);
        let color = if i == n { PINK } else { TRACK };
        k.line([x, 304.0], [x + 42.0, 304.0], color, if i == n { 4.0 } else { 2.0 });
    }
    for (i, c) in v.typing.text.chars().enumerate() {
        k.text(slot(i) + 21.0, 268.0, &c.to_string(), "#ffffff", 50.0, At::Middle, true);
    }
    k.text(field[0] + field[2], 356.0, &format!("{n} of {NAME_MAX} letters"), DIM, 19.0, At::End, false);
    let done = if n == 0 { "No name" } else { "Done" };
    let keys = |k: &mut Ink<'_>, on: bool| {
        for (row, letters) in LETTERS.iter().enumerate() {
            for column in 0..letters.len().min(COLUMNS) {
                let r = key(row, column);
                if lit(v.focus, r) != on {
                    continue;
                }
                if !on {
                    k.panel(r, 12.0);
                }
                let c = v.typing.letter(row, column).unwrap_or(' ');
                let ink = if on { FOCUS_INK } else { INK };
                k.text(r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, &c.to_string(), ink, 31.0, At::Middle, true);
            }
        }
        for (span, label) in [(SHIFT, if v.typing.capitals { "ABC" } else { "abc" }), (SPACE, "Space"), (DELETE, "Delete"), (DONE, done)] {
            let r = key(KEYS_ROW, span.start);
            if lit(v.focus, r) != on {
                continue;
            }
            if !on {
                k.rect(r, if span == DONE { KEY_DONE } else { KEY_WIDE }, None, 12.0);
            }
            let ink = if on { FOCUS_INK } else { INK };
            k.text(r[0] + r[2] / 2.0, r[1] + r[3] / 2.0, label, ink, 25.0, At::Middle, true);
        }
    };
    keys(k, false);
    focus_box(k, v.focus, 12.0);
    keys(k, true);
    hints(
        k,
        &[
            (confirm_glyph(v.east), "Type"),
            (Glyph::Square, "Delete"),
            (Glyph::Triangle, "Space"),
            (Glyph::Text("L1"), "Capitals"),
            (Glyph::Text("OPTIONS"), "Done"),
            (back_glyph(v.east), "Back"),
        ],
    );
}

/// Which of a DualSense's buttons is A, B, X and Y in the game, for the layout's number.
fn legend(layout: i64) -> Option<[(Glyph, &'static str); 4]> {
    use Glyph::{Circle, Cross, Square, Triangle};
    Some(match layout {
        SWITCH_2 | 0 => [(Circle, "A"), (Cross, "B"), (Triangle, "X"), (Square, "Y")],
        logic::PLAYSTATION | 1 => [(Cross, "A"), (Circle, "B"), (Square, "X"), (Triangle, "Y")],
        2 => [(Cross, "A"), (Circle, "B"), (Triangle, "X"), (Square, "Y")],
        _ => return None,
    })
}

fn settings_page(k: &mut Ink<'_>, v: &View) {
    heading(k, "Settings", "For everyone who plays. All the others are in the options menu while you play.");
    k.push(format_args!("[\"clip\",{:.2},{LIST_TOP:.2},{:.2},{LIST_HEIGHT:.2}]", LEFT - 8.0, WIDTH + 16.0));
    let top = LIST_TOP - v.scroll;
    let focus = [v.focus[0], v.focus[1] + top, v.focus[2], v.focus[3]];
    let list = |k: &mut Ink<'_>, on: bool| {
        let mut row = 0;
        for (item, (y, h)) in logic::ITEMS.iter().zip(list_places()) {
            let y = y + top;
            let shown = y + h > LIST_TOP && y < LIST_TOP + LIST_HEIGHT;
            match item {
                Item::Group(t) => {
                    if shown && !on {
                        k.text(LEFT + 2.0, y + h - 18.0, t, PINK, 21.0, At::Start, true);
                    }
                }
                Item::Row(r) => {
                    let at = row;
                    row += 1;
                    if !shown || lit(focus, [LEFT, y, WIDTH, h - 4.0]) != on {
                        continue;
                    }
                    let mid = y + (h - 4.0) / 2.0;
                    let ink = if on { FOCUS_INK } else { INK };
                    if !on {
                        k.panel([LEFT, y, WIDTH, h - 4.0], 12.0);
                    }
                    k.text(LEFT + 24.0, mid, r.label, ink, 25.0, At::Start, on);
                    let value = v.values.get(at).copied().unwrap_or(r.default);
                    let right = LEFT + WIDTH - 24.0;
                    match r.kind {
                        Kind::Reset => {}
                        Kind::Pick(_) | Kind::Range(..) => {
                            let word = v.words.get(at).map(String::as_str).unwrap_or_default();
                            k.text(right - 24.0, mid, word, if on { FOCUS_INK } else { "#cfc4e6" }, 25.0, At::End, on);
                            let mut left = right - 24.0 - (k.wide)(word, 25.0, on);
                            if let Kind::Range(lo, hi, _) = r.kind {
                                #[allow(clippy::cast_precision_loss, reason = "a small range")]
                                let share = ((value - lo) as f32 / (hi - lo).max(1) as f32).clamp(0.0, 1.0);
                                // (at one place for every number, the widest one's)
                                let (bx, bw) = (right - 24.0 - 100.0 - 190.0, 190.0);
                                k.rect([bx, mid - 4.0, bw, 8.0], if on { "#c3bbd6" } else { TRACK }, None, 4.0);
                                let fill = if on { "#6a49c9" } else { "#9a84d2" };
                                k.rect([bx, mid - 4.0, (bw * share).max(8.0), 8.0], fill, None, 4.0);
                                left = bx;
                            }
                            if on {
                                let x = left - 14.0;
                                k.shape(&[[x - 9.0, mid], [x, mid - 7.0], [x, mid + 7.0]], Some(FOCUS_MUTED), None);
                                k.shape(&[[right, mid], [right - 9.0, mid - 7.0], [right - 9.0, mid + 7.0]], Some(FOCUS_MUTED), None);
                            }
                        }
                    }
                }
            }
        }
    };
    list(k, false);
    focus_box(k, focus, 12.0);
    list(k, true);
    k.push(format_args!("[\"unclip\"]"));
    // (where the list goes on)
    let most = item_top(f32::MAX);
    if most > 0.0 {
        let (x, h) = (LEFT + WIDTH + 14.0, LIST_HEIGHT * LIST_HEIGHT / list_height());
        k.rect([x, LIST_TOP, 5.0, LIST_HEIGHT], PANEL, None, 2.5);
        k.rect([x, LIST_TOP + (LIST_HEIGHT - h) * (v.scroll / most).clamp(0.0, 1.0), 5.0, h], SIGN_LINE, None, 2.5);
    }
    if let Some(r) = logic::rows().nth(v.setting) {
        let value = v.values.get(v.setting).copied().unwrap_or(r.default);
        k.text(LEFT + 2.0, 876.0, r.help, INK, 22.0, At::Start, false);
        if r.key == logic::LAYOUT
            && let Some(all) = legend(value)
        {
            let mut x = LEFT + 2.0;
            for (g, t) in all {
                x += k.glyph(x, 930.0, g) + 10.0;
                let is = format!("is {t}");
                k.text(x, 930.0, &is, INK, 24.0, At::Start, true);
                x += (k.wide)(&is, 24.0, true) + 34.0;
            }
        }
    }
    hints(k, &[(Glyph::Ways, "Change"), (back_glyph(v.east), "Back")]);
}

fn reset_page(k: &mut Ink<'_>, v: &View) {
    heading(k, "Reset settings", "The names and everyone\u{2019}s saves stay as they are.");
    question(k, v, "Put every setting back to how it was on the first start?", "Keep my settings", "Reset");
}

/// The Canvas's commands for `v`.
fn draw(v: &View, wide: Wide<'_>) -> String {
    let mut k = Ink { out: String::new(), wide };
    if v.loading {
        let name = v.people.get(v.person).map(|p| p.name.clone()).unwrap_or_default();
        k.text(LEFT, 930.0, "Loading\u{2026}", INK, 40.0, At::Start, true);
        k.text(LEFT + 2.0, 980.0, &format!("Playing as {name}"), MUTED, 23.0, At::Start, false);
        return k.out;
    }
    match v.page {
        Page::Main | Page::Quit => main_page(&mut k, v),
        Page::Name => name_page(&mut k, v),
        Page::Settings => settings_page(&mut k, v),
        Page::Reset => reset_page(&mut k, v),
    }
    k.out
}

/// The screen's batch (UI's ops) for `v`, its root's id with it. The picture draws nothing until it is handed over.
#[must_use]
pub fn build(v: &View, wide: Wide<'_>) -> (String, u32) {
    let whole = r#""position":"absolute","inset":{"left":0,"top":0},"size":{"width":"100%","height":"100%"}"#;
    let mut ops = vec![
        "[\"reset\"]".to_owned(),
        format!(r#"["style",1,{{"size":{{"width":"100%","height":"100%"}},"alignItems":"center","justifyContent":"center","background":"{GROUND}"}}]"#),
        format!(r#"["style",2,{{{whole}}}]"#),
        r#"["style",3,{"size":{"width":1920,"height":1080},"flexShrink":0}]"#.to_owned(),
        format!(r##"["style",4,{{{whole},"background":"#000000{:02x}"}}]"##, v.fade),
        r#"["create",1,"Box",{"style":1}]"#.to_owned(),
        format!(r#"["create",2,"Image",{{"style":2,"src":{},"fit":"cover"}}]"#, js(ART_SRC)),
        "[\"insert\",1,2,0]".to_owned(),
        r#"["create",3,"Canvas",{"style":3}]"#.to_owned(),
        "[\"insert\",1,3,0]".to_owned(),
        format!("[\"draw\",3,[{}]]", draw(v, wide)),
    ];
    if v.fade > 0 {
        ops.push(r#"["create",4,"Box",{"style":4}]"#.to_owned());
        ops.push("[\"insert\",1,4,0]".to_owned());
    }
    (format!("[{}]", ops.join(",")), 1)
}

/// The widths of the texts drawn so far, in the UI's own fonts.
#[derive(Default)]
struct Widths {
    measurer: Option<Measurer>,
    known: HashMap<(String, u32, bool), f32>,
}

impl Widths {
    fn of(&mut self, t: &str, size: f32, bold: bool) -> f32 {
        let key = (t.to_owned(), size.to_bits(), bold);
        if let Some(w) = self.known.get(&key) {
            return *w;
        }
        let style = TextStyle { size, weight: if bold { 700.0 } else { 400.0 }, wrap: false, ..TextStyle::default() };
        let w = self.measurer.get_or_insert_with(Measurer::new).measure(t, &style, None).0;
        self.known.insert(key, w);
        w
    }
}

/// The screen's state between presents.
#[derive(Default)]
pub struct Launcher {
    shadow: Shadow,
    shown: Option<View>,
    art_sent: bool,
    widths: Widths,
}

impl Launcher {
    /// One present: the view and the title's picture once it is read (`None`: the menu is not up) made the UI's, its
    /// messages handed to `send`.
    pub fn tick(&mut self, v: Option<(&View, Option<&Art>)>, send: &mut dyn FnMut(Msg)) {
        let Some((v, art)) = v else {
            if self.shown.take().is_some() {
                self.shadow = Shadow::default();
                self.widths = Widths::default();
                if std::mem::take(&mut self.art_sent) {
                    send(Msg::ImageGone { mod_serial: SERIAL, src: Arc::from(ART_SRC) });
                }
                send(Msg::Gone(SERIAL));
            }
            return;
        };
        if self.shown.as_ref() != Some(v) {
            self.shown = Some(v.clone());
            self.batch(v, send);
        }
        // (after the first tree: the UI keeps a picture for a tree's owner it knows)
        if let (Some(a), false) = (art, self.art_sent) {
            self.art_sent = true;
            send(Msg::Image {
                mod_serial: SERIAL,
                src: Arc::from(ART_SRC),
                id: ART_ID,
                width: a.width,
                height: a.height,
                rgba: Arc::clone(&a.rgba),
            });
        }
    }

    fn batch(&mut self, v: &View, send: &mut dyn FnMut(Msg)) {
        let widths = &mut self.widths;
        let (ops, root) = build(v, &mut |t, size, bold| widths.of(t, size, bold));
        let batch = match serde_json::from_str::<serde_json::Value>(&ops) {
            Ok(b) => b,
            Err(e) => {
                host_sys::log::warn(&format!("start menu: its screen is not JSON: {e}"));
                return;
            }
        };
        match self.shadow.commit(&batch, Grants::default(), &|_| Ok(())) {
            Ok(mut changes) => {
                changes.push(Change::Mount(root, Surface::Screen));
                send(Msg::Batch { mod_serial: SERIAL, id: Arc::from(ID), name: Arc::from("Start menu"), changes });
            }
            Err(e) => host_sys::log::warn(&format!("start menu: its screen was refused: {e}")),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn view(page: Page) -> View {
        let people = (1..=4)
            .map(|i| Person {
                name: if i == 1 { "Phillip \"P\"".into() } else { format!("Player {i}") },
                named: i == 1,
                saves: if i == 1 { 3 } else { 0 },
                ago: if i == 1 { "an hour ago".into() } else { String::new() },
            })
            .collect();
        let values: Vec<i64> = logic::rows().map(|r| r.default).collect();
        let words = logic::rows().zip(&values).map(|(r, v)| logic::word(r, *v)).collect();
        let mut v = View { page, people, values, words, ..View::default() };
        v.focus = focus(&v);
        v
    }

    #[test]
    fn every_page_is_a_batch_ui_takes() {
        let takes = |v: &View| {
            let mut widths = Widths::default();
            let b: serde_json::Value = serde_json::from_str(&build(v, &mut |t, s, b| widths.of(t, s, b)).0).unwrap();
            Shadow::default().commit(&b, Grants::default(), &|_| Ok(())).unwrap();
        };
        for page in [Page::Main, Page::Name, Page::Settings, Page::Quit, Page::Reset] {
            let mut v = view(page);
            v.fade = 40;
            v.count = Some(9);
            for i in 0..if page == Page::Settings { logic::rows().count() } else { 1 } {
                v.setting = i;
                v.scroll = scrolled(i, v.scroll);
                v.focus = focus(&v);
                takes(&v);
            }
        }
        takes(&View { loading: true, ..view(Page::Main) });
        takes(&View::default());
    }

    #[test]
    fn it_is_built_again_only_on_a_change_and_goes_whole() {
        let mut l = Launcher::default();
        let mut sent = Vec::new();
        let mut v = view(Page::Main);
        let art = Art { width: 1, height: 1, rgba: Arc::from([1u8, 2, 3, 255].as_slice()) };
        l.tick(Some((&v, None)), &mut |m| sent.push(m));
        assert!(matches!(&sent[..], [Msg::Batch { mod_serial: SERIAL, .. }]), "without its picture yet");
        sent.clear();
        l.tick(Some((&v, None)), &mut |m| sent.push(m));
        assert!(sent.is_empty());
        l.tick(Some((&v, Some(&art))), &mut |m| sent.push(m));
        assert!(matches!(&sent[..], [Msg::Image { .. }]));
        sent.clear();
        v.row = 1;
        l.tick(Some((&v, Some(&art))), &mut |m| sent.push(m));
        assert!(matches!(&sent[..], [Msg::Batch { .. }]));
        sent.clear();
        l.tick(None, &mut |m| sent.push(m));
        assert!(matches!(&sent[..], [Msg::ImageGone { .. }, Msg::Gone(SERIAL)]));
        sent.clear();
        l.tick(None, &mut |m| sent.push(m));
        assert!(sent.is_empty());
        // (the picture there at once: its tree first all the same)
        l.tick(Some((&v, Some(&art))), &mut |m| sent.push(m));
        assert!(matches!(&sent[..], [Msg::Batch { .. }, Msg::Image { .. }]));
    }

    /// The focus takes a moment from one key or row to the next: what is written dark is what it is on now, not what it is on
    /// its way to (dark on the dark ground until it came: a letter that vanished).
    #[test]
    fn only_what_the_focus_is_on_is_written_dark() {
        let dark = |v: &View| -> Vec<String> {
            let mut widths = Widths::default();
            let all = format!("[{}]", draw(v, &mut |t, s, b| widths.of(t, s, b)));
            let all: Vec<serde_json::Value> = serde_json::from_str(&all).unwrap();
            let of = |c: &serde_json::Value| c.as_array().unwrap().iter().any(|x| x.as_str() == Some(FOCUS_INK));
            all.iter().filter(|c| of(c)).map(|c| c.as_array().unwrap().iter().filter_map(|x| x.as_str()).nth(1).unwrap().to_owned()).collect()
        };
        let mut v = view(Page::Name);
        v.typing = logic::Typing { text: String::new(), at: (0, 2), capitals: true };
        v.focus = key(0, 0);
        assert_eq!(dark(&v), ["A"], "the focus is still there");
        v.focus[0] += KEY_PITCH / 2.0;
        assert_eq!(dark(&v), [""; 0], "between two keys");
        for (focus, want) in [(key(0, 1), "B"), (key(0, 2), "C"), (key(KEYS_ROW, SPACE.start), "Space")] {
            v.focus = focus;
            assert_eq!(dark(&v), [want]);
        }
        for (page, want) in [
            (Page::Main, vec!["Play as Phillip \"P\""]),
            (Page::Quit, vec!["Stay"]),
            (Page::Reset, vec!["Keep my settings"]),
            (Page::Settings, vec!["Button layout", "PlayStation"]),
        ] {
            let mut v = view(page);
            assert_eq!(dark(&v), want);
            // (the choice moved on, the focus not yet)
            (v.row, v.yes, v.setting) = (2, true, 3);
            assert_eq!(dark(&v), want, "{page:?}");
        }
    }

    #[test]
    fn the_settings_row_in_focus_is_in_the_window() {
        let mut scroll = 0.0;
        let n = logic::rows().count();
        for at in (0..n).chain((0..n).rev()) {
            scroll = scrolled(at, scroll);
            let (y, h) = row_place(at);
            assert!(y - scroll >= -0.01 && y + h - scroll <= LIST_HEIGHT + 0.01, "row {at}: {y} {h} {scroll}");
        }
        assert!(scrolled(0, 500.0).abs() < 0.01, "back at the top");
        // (the window always begins at a whole item, the last one too)
        let tops: Vec<f32> = list_places().iter().map(|p| p.0).collect();
        for at in (0..n).chain((0..n).rev()) {
            scroll = scrolled(at, scroll);
            assert!(tops.iter().any(|t| (t - scroll).abs() < 0.01), "row {at}: {scroll}");
        }
    }

    /// Nothing the pages write runs past its place: a name of twelve of the widest letters too.
    #[test]
    fn the_texts_have_the_room_they_need() {
        let mut w = Widths::default();
        for r in logic::rows() {
            assert!(w.of(r.help, 22.0, false) < 960.0, "{}: {}", r.label, w.of(r.help, 22.0, false));
            let label = w.of(r.label, 25.0, true);
            let widest = match r.kind {
                Kind::Pick(of) => of.iter().map(|(_, t)| w.of(t, 25.0, true)).fold(0.0, f32::max),
                Kind::Range(..) => 190.0 + 100.0,
                Kind::Reset => 0.0,
            };
            assert!(label + widest < WIDTH - 130.0, "{}: {label} and {widest}", r.label);
        }
        let mut wide = |t: &str, s: f32, b: bool| w.of(t, s, b);
        let mut k = Ink { out: String::new(), wide: &mut wide };
        let name = "WWWWWWWWWWWW";
        let size = k.fitted(name, 25.0, true, 160.0);
        assert!((8.0..25.0).contains(&size) && (k.wide)(name, size, true) <= 161.0, "{size}");
    }
}
