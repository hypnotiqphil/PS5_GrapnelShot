//! What the start menu does with each button, apart from how it is drawn ([`crate::screens::launcher`]) and from what is
//! behind it (the [`World`]: the settings file, the people's names).

use api::people::COUNT;

use crate::people::{N, NAME_MAX};

/// The controller's buttons by their place, as the host counts them (`HOS_PAD_*`, gpu/vk/vk_api.h).
pub mod pad {
    /// The bottom one: a DualSense's cross.
    pub const SOUTH: u32 = 0;
    /// The right one: its circle.
    pub const EAST: u32 = 1;
    /// The left one: its square.
    pub const WEST: u32 = 2;
    /// The top one: its triangle.
    pub const NORTH: u32 = 3;
    /// Its Options.
    pub const START: u32 = 6;
    /// Its L1.
    pub const L1: u32 = 9;
    /// Its R1.
    pub const R1: u32 = 10;
    /// The D-pad, or the left stick pushed that way.
    pub const UP: u32 = 11;
    /// Likewise.
    pub const DOWN: u32 = 12;
    /// Likewise.
    pub const LEFT: u32 = 13;
    /// Likewise.
    pub const RIGHT: u32 = 14;
}

/// What a button asks of the menu.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Press {
    /// A way.
    Up,
    /// A way.
    Down,
    /// A way.
    Left,
    /// A way.
    Right,
    /// The button that is A in the game.
    Confirm,
    /// The button that is B in the game.
    Back,
    /// Square.
    Square,
    /// Triangle.
    Triangle,
    /// L1 or R1.
    Shoulder,
    /// Options.
    Options,
}

/// What `button` asks, with the right face button confirming (`east`: the Switch's layouts) or the bottom one.
#[must_use]
pub fn press_of(button: u32, east: bool) -> Option<Press> {
    Some(match button {
        pad::UP => Press::Up,
        pad::DOWN => Press::Down,
        pad::LEFT => Press::Left,
        pad::RIGHT => Press::Right,
        pad::EAST if east => Press::Confirm,
        pad::SOUTH if east => Press::Back,
        pad::SOUTH => Press::Confirm,
        pad::EAST => Press::Back,
        pad::WEST => Press::Square,
        pad::NORTH => Press::Triangle,
        pad::L1 | pad::R1 => Press::Shoulder,
        pad::START => Press::Options,
        _ => return None,
    })
}

const MS: i64 = 1_000_000;
/// The buttons the menu looks at, in the order it takes them when several go down at once.
const BUTTONS: [u32; 11] = [
    pad::UP,
    pad::DOWN,
    pad::LEFT,
    pad::RIGHT,
    pad::WEST,
    pad::NORTH,
    pad::L1,
    pad::R1,
    pad::SOUTH,
    pad::EAST,
    pad::START,
];
/// The ones that repeat while held: the ways, and Square (it deletes a letter).
const REPEATED: [u32; 5] = [pad::UP, pad::DOWN, pad::LEFT, pad::RIGHT, pad::WEST];

/// The buttons from one step to the next: those that went down, and a held one's repeats, the first after 0.35 s, then
/// 12 a second, 30 a second once held 1.5 s (the options menu's: gpu/vk/vk_ui_keys.h). A button already down as the menu
/// comes up is no press until it was let go.
#[derive(Debug, Default)]
pub struct Pads {
    held: Option<u32>,
    hold: Option<Hold>,
}

#[derive(Debug)]
struct Hold {
    button: u32,
    since: i64,
    next: i64,
}

impl Pads {
    /// `raw`: the buttons down now (`1 << HOS_PAD_*`); `now`: ns. The buttons that count as pressed.
    pub fn step(&mut self, raw: u32, now: i64) -> Vec<u32> {
        let Some(before) = self.held.replace(raw) else { return Vec::new() };
        let mut out: Vec<u32> = BUTTONS.iter().copied().filter(|b| raw & !before & (1 << b) != 0).collect();
        if self.hold.as_ref().is_some_and(|h| raw & (1 << h.button) == 0) {
            self.hold = None;
        }
        if let Some(button) = out.iter().copied().find(|b| REPEATED.contains(b)) {
            self.hold = Some(Hold { button, since: now, next: now + 350 * MS });
        } else if let Some(h) = self.hold.as_mut().filter(|h| now >= h.next) {
            h.next = now + if now - h.since > 1500 * MS { 33 * MS } else { 83 * MS };
            out.push(h.button);
        }
        out
    }
}

/// What is behind the menu.
pub trait World {
    /// A setting's number now, its default when it has no line.
    fn value(&self, row: &Row) -> i64;
    /// A setting's number set.
    fn set(&mut self, row: &Row, value: i64);
    /// Every setting back to its first value.
    fn reset(&mut self);
    /// `person`'s name, empty when they have none.
    fn name(&self, person: u32) -> String;
    /// `person`'s name set.
    fn set_name(&mut self, person: u32, name: &str);
    /// Whether `person` has a save.
    fn has_saves(&self, person: u32) -> bool;
}

/// The pages.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Page {
    /// The people, and what to do.
    #[default]
    Main,
    /// The letters, for a name.
    Name,
    /// The settings.
    Settings,
    /// Whether to quit.
    Quit,
    /// Whether to reset the settings.
    Reset,
}

/// The main page's rows.
pub const PLAY: usize = 0;
/// Likewise.
pub const NAME: usize = 1;
/// Likewise.
pub const SETTINGS: usize = 2;
/// Likewise.
pub const QUIT: usize = 3;
/// How many there are.
pub const MAIN_ROWS: usize = 4;

/// How a setting is changed.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Kind {
    /// One of these numbers, each with its word.
    Pick(&'static [(i64, &'static str)]),
    /// From the first to the second, by the third.
    Range(i64, i64, i64),
    /// No setting: Reset settings.
    Reset,
}

/// A setting's row.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Row {
    /// Its line in the settings file.
    pub key: &'static str,
    /// The mod whose setting it is (its folder in `game/mods/`): the file's table for the line.
    pub of: &'static str,
    /// Its name here.
    pub label: &'static str,
    /// What it does.
    pub help: &'static str,
    /// Its value with no line.
    pub default: i64,
    /// Its values.
    pub kind: Kind,
}

/// What the settings page lists.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Item {
    /// A heading.
    Group(&'static str),
    /// A row.
    Row(Row),
}

const OFF_ON: Kind = Kind::Pick(&[(0, "Off"), (1, "On")]);

const fn row(
    of: &'static str,
    key: &'static str,
    label: &'static str,
    default: i64,
    kind: Kind,
    help: &'static str,
) -> Item {
    Item::Row(Row { key, of, label, help, default, kind })
}

/// The Layout preset's number for the Switch 2 controller's own buttons.
pub const SWITCH_2: i64 = 3;
/// Its number for the controller's own kind, a PlayStation one here.
pub const PLAYSTATION: i64 = 5;
/// The button layout's line.
pub const LAYOUT: &str = "layout_preset";

/// The settings page. Every key is a setting the built-in mods declare and the settings file keeps (the tests hold the
/// defaults and the values to theirs); every other setting is in the game's own options menu.
pub const ITEMS: &[Item] = &[
    Item::Group("Controls"),
    row(
        "controls",
        LAYOUT,
        "Button layout",
        PLAYSTATION,
        Kind::Pick(&[(PLAYSTATION, "PlayStation"), (SWITCH_2, "Switch 2")]),
        "Which button does what in the game. Switch 2 has A on the right, where the Switch has it.",
    ),
    row(
        "controls",
        "button_prompts",
        "Button icons",
        0,
        Kind::Pick(&[(0, "PlayStation"), (1, "Switch")]),
        "The buttons the game shows in its messages. They follow the layout above.",
    ),
    row("controls", "invert_camera_y", "Invert camera up and down", 0, OFF_ON, "Turns the right stick's up and down around."),
    row("controls", "invert_camera_x", "Invert camera left and right", 0, OFF_ON, "Turns the right stick's left and right around."),
    row("controls", "camera_speed", "Camera speed", 100, Kind::Range(50, 400, 25), "How fast the right stick turns the camera."),
    row(
        "sprint-walk",
        "sprint",
        "Sprint",
        0,
        OFF_ON,
        "Click the left stick and hold it while you move: Link runs without rolling.",
    ),
    row(
        "controls",
        "vibration",
        "Vibration",
        0,
        Kind::Pick(&[(0, "Automatic"), (1, "Basic"), (2, "Off")]),
        "Automatic plays the best your controller can do.",
    ),
    Item::Group("Picture"),
    row(
        "graphics",
        "resolution",
        "Render resolution",
        0,
        Kind::Pick(&[
            (4, "50 %"),
            (5, "58 %"),
            (3, "67 %"),
            (2, "75 %"),
            (8, "83 %"),
            (9, "92 %"),
            (1, "100 %"),
        ]),
        "Lower runs smoother, higher looks sharper. 75 % is what the game starts with.",
    ),
    row(
        "fps-counter",
        "fps_counter",
        "Frame rate counter",
        0,
        Kind::Pick(&[(0, "Off"), (1, "On")]),
        "The frames per second in a corner of the screen.",
    ),
    Item::Group("Sound and text"),
    row("audio", "volume", "Volume", 100, Kind::Range(0, 100, 5), "How loud the game plays."),
    row(
        "text",
        "text_speed",
        "Text speed",
        0,
        Kind::Pick(&[(0, "Normal"), (1, "2x"), (2, "4x"), (3, "Instant")]),
        "How fast the letters of a message appear.",
    ),
    row(
        "text",
        "text_size",
        "Text size",
        0,
        Kind::Pick(&[(0, "Original"), (1, "110 %"), (2, "125 %"), (3, "150 %"), (4, "175 %")]),
        "How large the messages are.",
    ),
    Item::Group("When you press Play"),
    row(
        "skip-title",
        "skip_title_screen",
        "Skip the title screen",
        0,
        OFF_ON,
        "Goes straight into the newest save of the person who plays.",
    ),
    row("skip-title", "skip_opening", "Skip the opening", 0, OFF_ON, "A new game starts without the opening movie."),
    row(
        "",
        "",
        "Reset settings",
        0,
        Kind::Reset,
        "Puts every setting back to how it was on the first start. Names and saves stay.",
    ),
];

/// The rows of [`ITEMS`], without the headings.
pub fn rows() -> impl Iterator<Item = &'static Row> {
    ITEMS.iter().filter_map(|i| match i {
        Item::Row(r) => Some(r),
        Item::Group(_) => None,
    })
}

/// A row's number (`Range`) or its word (`Pick`): what the page shows at its right. A value the page does not offer (the
/// options menu has more) has the word it has there.
#[must_use]
pub fn word(row: &Row, value: i64) -> String {
    match row.kind {
        Kind::Pick(of) => match of.iter().find(|(v, _)| *v == value) {
            Some((_, w)) => (*w).to_owned(),
            None => declared(row.key, value).unwrap_or("Custom").to_owned(),
        },
        Kind::Range(..) => format!("{value} %"),
        Kind::Reset => String::new(),
    }
}

/// The word the options menu has for a choice's value.
fn declared(key: &str, value: i64) -> Option<&'static str> {
    let of = crate::registry::NATIVE_MODS.iter().flat_map(|m| m.manifest().settings.iter()).find(|d| d.key == key)?;
    match &of.kind {
        api::settings::SettingKind::Choice { choices, .. } => choices.get(usize::try_from(value).ok()?).copied(),
        _ => None,
    }
}

/// The value `by` (-1 or 1) from `value`: round at the ends for a pick, held there for a range.
#[must_use]
pub fn stepped(row: &Row, value: i64, by: i64) -> i64 {
    match row.kind {
        Kind::Pick(of) => {
            let n = i64::try_from(of.len()).unwrap_or(1);
            let to = match of.iter().position(|(v, _)| *v == value) {
                Some(at) => (i64::try_from(at).unwrap_or(0) + by).rem_euclid(n),
                // (a value of the options menu that has no word here: on to the first or the last)
                None if by > 0 => 0,
                None => n - 1,
            };
            usize::try_from(to).ok().and_then(|to| of.get(to)).map_or(value, |(v, _)| *v)
        }
        Kind::Range(lo, hi, step) => (value + by * step).clamp(lo, hi),
        Kind::Reset => value,
    }
}

/// The letters, row by row; the last row is [`SHIFT`], [`SPACE`], [`DELETE`] and [`DONE`].
pub const LETTERS: [&str; 4] = ["ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ-.'_", "0123456789"];
/// Letters in a row.
pub const COLUMNS: usize = 10;
/// The last row's keys, by the columns each covers.
pub const SHIFT: std::ops::Range<usize> = 0..2;
/// Likewise.
pub const SPACE: std::ops::Range<usize> = 2..6;
/// Likewise.
pub const DELETE: std::ops::Range<usize> = 6..8;
/// Likewise.
pub const DONE: std::ops::Range<usize> = 8..10;
/// The last row.
pub const KEYS_ROW: usize = LETTERS.len();

/// The last row's key at `column`.
#[must_use]
pub fn last_row_key(column: usize) -> std::ops::Range<usize> {
    [SHIFT, SPACE, DELETE, DONE].into_iter().find(|k| k.contains(&column)).unwrap_or(DONE)
}

/// A name being typed.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Typing {
    /// So far.
    pub text: String,
    /// Where the focus is: its row (the last: [`KEYS_ROW`]) and its column.
    pub at: (usize, usize),
    /// Capitals now.
    pub capitals: bool,
}

impl Typing {
    fn new(text: String) -> Self {
        let capitals = starts_word(&text);
        Self { text, at: (0, 0), capitals }
    }

    /// The letter at a place, as it would be typed.
    #[must_use]
    pub fn letter(&self, row: usize, column: usize) -> Option<char> {
        let c = LETTERS.get(row)?.chars().nth(column)?;
        Some(if self.capitals { c } else { c.to_ascii_lowercase() })
    }

    fn add(&mut self, c: char) {
        if self.text.chars().count() >= NAME_MAX || (c == ' ' && (self.text.is_empty() || self.text.ends_with(' '))) {
            return;
        }
        self.text.push(c);
        // (a word's first letter a capital by itself, the ones after it not)
        self.capitals = starts_word(&self.text);
    }

    fn delete(&mut self) {
        self.text.pop();
        self.capitals = starts_word(&self.text);
    }

    fn way(&mut self, rows: i64, columns: i64) {
        let wrap = |v: usize, by: i64, n: usize| {
            let n = i64::try_from(n).unwrap_or(1);
            usize::try_from((i64::try_from(v).unwrap_or(0) + by).rem_euclid(n)).unwrap_or(0)
        };
        let (row, column) = self.at;
        if columns != 0 && row == KEYS_ROW {
            // (the last row's keys are wider: past the whole key)
            let k = last_row_key(column);
            self.at.1 = if columns > 0 { wrap(k.end - 1, 1, COLUMNS) } else { wrap(k.start, -1, COLUMNS) };
            return;
        }
        self.at = (wrap(row, rows, KEYS_ROW + 1), wrap(column, columns, COLUMNS));
    }
}

/// Whether the next letter begins a word.
fn starts_word(text: &str) -> bool {
    text.is_empty() || text.ends_with([' ', '-', '.'])
}

/// How the menu ends.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum End {
    /// The game goes on.
    Play,
    /// The title closes.
    Quit,
}

/// The menu.
#[derive(Debug, Clone, Default)]
pub struct Menu {
    /// The page up.
    pub page: Page,
    /// Who is chosen, 1 to [`COUNT`].
    pub person: u32,
    /// The main page's row.
    pub row: usize,
    /// The settings page's row, among [`rows`].
    pub setting: usize,
    /// The name being typed ([`Page::Name`]).
    pub typing: Typing,
    /// The question's answer the focus is on: yes ([`Page::Quit`], [`Page::Reset`]).
    pub yes: bool,
    /// Its end, once there is one.
    pub end: Option<End>,
    /// Whose name was asked for already, on their first Play.
    asked: [bool; N],
    /// The name was asked for by Play: it plays once it is given.
    play_after: bool,
}

impl Menu {
    /// The menu with `person` chosen and Play in focus.
    #[must_use]
    pub fn new(person: u32) -> Self {
        Self { person: api::people::known(person), ..Self::default() }
    }

    /// One press.
    pub fn press(&mut self, p: Press, w: &mut dyn World) {
        if self.end.is_some() {
            return;
        }
        match self.page {
            Page::Main => self.main(p, w),
            Page::Name => self.name(p, w),
            Page::Settings => self.settings(p, w),
            Page::Quit | Page::Reset => self.question(p, w),
        }
    }

    fn main(&mut self, p: Press, w: &mut dyn World) {
        match p {
            Press::Up => self.row = (self.row + MAIN_ROWS - 1) % MAIN_ROWS,
            Press::Down => self.row = (self.row + 1) % MAIN_ROWS,
            Press::Left => self.person = if self.person <= 1 { COUNT } else { self.person - 1 },
            Press::Right => self.person = if self.person >= COUNT { 1 } else { self.person + 1 },
            Press::Confirm => match self.row {
                PLAY => self.play(w),
                NAME => self.ask_name(w, false),
                SETTINGS => self.page = Page::Settings,
                _ => self.ask(Page::Quit),
            },
            Press::Square => self.ask_name(w, false),
            Press::Triangle => self.page = Page::Settings,
            Press::Options => self.play(w),
            Press::Back | Press::Shoulder => {}
        }
    }

    fn ask(&mut self, page: Page) {
        self.page = page;
        self.yes = false;
    }

    /// Play: at once, but for someone new, who is asked their name first (once: gone back from, the next Play plays).
    fn play(&mut self, w: &mut dyn World) {
        let new = w.name(self.person).is_empty() && !w.has_saves(self.person);
        let asked = self.asked.get_mut(self.person as usize - 1).is_none_or(|a| std::mem::replace(a, true));
        if new && !asked {
            self.ask_name(w, true);
        } else {
            self.end = Some(End::Play);
        }
    }

    fn ask_name(&mut self, w: &mut dyn World, play_after: bool) {
        self.typing = Typing::new(w.name(self.person));
        self.play_after = play_after;
        self.page = Page::Name;
    }

    fn name(&mut self, p: Press, w: &mut dyn World) {
        match p {
            Press::Up => self.typing.way(-1, 0),
            Press::Down => self.typing.way(1, 0),
            Press::Left => self.typing.way(0, -1),
            Press::Right => self.typing.way(0, 1),
            Press::Square => self.typing.delete(),
            Press::Triangle => self.typing.add(' '),
            Press::Shoulder => self.typing.capitals = !self.typing.capitals,
            Press::Options => self.named(w),
            Press::Back => self.page = Page::Main,
            Press::Confirm => {
                let (row, column) = self.typing.at;
                if let Some(c) = self.typing.letter(row, column) {
                    self.typing.add(c);
                    return;
                }
                match last_row_key(column) {
                    k if k == SHIFT => self.typing.capitals = !self.typing.capitals,
                    k if k == SPACE => self.typing.add(' '),
                    k if k == DELETE => self.typing.delete(),
                    _ => self.named(w),
                }
            }
        }
    }

    /// The name is given: kept, and on to the game when Play asked for it.
    fn named(&mut self, w: &mut dyn World) {
        let name = crate::people::clean(&self.typing.text);
        w.set_name(self.person, &name);
        self.page = Page::Main;
        self.row = PLAY;
        if self.play_after && !name.is_empty() {
            self.end = Some(End::Play);
        }
    }

    fn settings(&mut self, p: Press, w: &mut dyn World) {
        let n = rows().count();
        let Some(row) = rows().nth(self.setting) else {
            self.setting = 0;
            return;
        };
        match p {
            Press::Up => self.setting = (self.setting + n - 1) % n,
            Press::Down => self.setting = (self.setting + 1) % n,
            Press::Left | Press::Right | Press::Confirm => {
                let by = if p == Press::Left { -1 } else { 1 };
                match row.kind {
                    Kind::Reset if p == Press::Confirm => self.ask(Page::Reset),
                    Kind::Range(..) if p == Press::Confirm => {}
                    Kind::Reset => {}
                    _ => {
                        let now = w.value(row);
                        let to = stepped(row, now, by);
                        if to != now {
                            w.set(row, to);
                        }
                    }
                }
            }
            Press::Back | Press::Options | Press::Triangle => self.page = Page::Main,
            Press::Square | Press::Shoulder => {}
        }
    }

    fn question(&mut self, p: Press, w: &mut dyn World) {
        let from = if self.page == Page::Reset { Page::Settings } else { Page::Main };
        match p {
            Press::Up | Press::Down | Press::Left | Press::Right => self.yes = !self.yes,
            Press::Back => self.page = from,
            Press::Confirm => {
                if self.yes && self.page == Page::Reset {
                    w.reset();
                } else if self.yes {
                    self.end = Some(End::Quit);
                }
                self.page = from;
            }
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeMap;

    use super::*;

    #[derive(Default)]
    struct Fake {
        values: BTreeMap<String, i64>,
        names: BTreeMap<u32, String>,
        saves: Vec<u32>,
        resets: u32,
    }

    impl World for Fake {
        fn value(&self, row: &Row) -> i64 {
            self.values.get(row.key).copied().unwrap_or(row.default)
        }
        fn set(&mut self, row: &Row, value: i64) {
            self.values.insert(row.key.to_owned(), value);
        }
        fn reset(&mut self) {
            self.resets += 1;
            self.values.clear();
        }
        fn name(&self, person: u32) -> String {
            self.names.get(&person).cloned().unwrap_or_default()
        }
        fn set_name(&mut self, person: u32, name: &str) {
            self.names.insert(person, name.to_owned());
        }
        fn has_saves(&self, person: u32) -> bool {
            self.saves.contains(&person)
        }
    }

    fn presses(m: &mut Menu, w: &mut Fake, all: &[Press]) {
        for p in all {
            m.press(*p, w);
        }
    }

    /// `text` typed key by key, the focus walked there by the shortest rows and columns.
    fn type_text(m: &mut Menu, w: &mut Fake, text: &str) {
        for c in text.chars() {
            if c == ' ' {
                m.press(Press::Triangle, w);
                continue;
            }
            let row = LETTERS.iter().position(|r| r.contains(c.to_ascii_uppercase())).unwrap();
            let column = LETTERS[row].find(c.to_ascii_uppercase()).unwrap();
            while m.typing.at.0 != row {
                m.press(Press::Down, w);
            }
            while m.typing.at.1 != column {
                m.press(Press::Right, w);
            }
            if c.is_ascii_alphabetic() && m.typing.capitals != c.is_ascii_uppercase() {
                m.press(Press::Shoulder, w);
            }
            m.press(Press::Confirm, w);
        }
    }

    #[test]
    fn play_is_one_press_for_who_has_saves() {
        let mut w = Fake { saves: vec![1], ..Fake::default() };
        let mut m = Menu::new(1);
        m.press(Press::Confirm, &mut w);
        assert_eq!((m.end, m.person), (Some(End::Play), 1), "no name asked: their saves are there");
        m.press(Press::Right, &mut w);
        assert_eq!(m.person, 1, "nothing after the end");
    }

    #[test]
    fn someone_new_is_asked_their_name_once_and_plays() {
        let mut w = Fake { saves: vec![1], ..Fake::default() };
        let mut m = Menu::new(1);
        presses(&mut m, &mut w, &[Press::Right, Press::Confirm]);
        assert_eq!((m.page, m.person, m.end), (Page::Name, 2, None));
        type_text(&mut m, &mut w, "Morgan");
        m.press(Press::Options, &mut w);
        assert_eq!((m.end, w.name(2).as_str()), (Some(End::Play), "Morgan"));
        // (gone back from: back on the page, and the next Play plays)
        let mut m = Menu::new(3);
        presses(&mut m, &mut w, &[Press::Options, Press::Back]);
        assert_eq!((m.page, m.end), (Page::Main, None));
        m.press(Press::Options, &mut w);
        assert_eq!(m.end, Some(End::Play));
        assert_eq!(w.name(3), "");
        // (an empty name given: no name, and back to the page)
        let mut m = Menu::new(4);
        presses(&mut m, &mut w, &[Press::Confirm, Press::Options]);
        assert_eq!((m.page, m.end), (Page::Main, None));
    }

    #[test]
    fn a_name_is_changed_and_does_not_play() {
        let mut w = Fake { saves: vec![1], ..Fake::default() };
        let mut m = Menu::new(1);
        presses(&mut m, &mut w, &[Press::Down, Press::Confirm]);
        assert_eq!(m.page, Page::Name);
        assert!(m.typing.capitals, "the first letter a capital");
        type_text(&mut m, &mut w, "Rosalie");
        assert!(!m.typing.capitals, "the others not");
        // (Done by its key)
        while m.typing.at.0 != KEYS_ROW {
            m.press(Press::Down, &mut w);
        }
        while last_row_key(m.typing.at.1) != DONE {
            m.press(Press::Right, &mut w);
        }
        m.press(Press::Confirm, &mut w);
        assert_eq!((m.page, m.row, m.end, w.name(1).as_str()), (Page::Main, PLAY, None, "Rosalie"));
        // (Square opens it again, with the name there; it deletes; back leaves it as it was)
        m.press(Press::Square, &mut w);
        assert_eq!(m.typing.text, "Rosalie");
        presses(&mut m, &mut w, &[Press::Square, Press::Square]);
        assert_eq!(m.typing.text, "Rosal");
        m.press(Press::Back, &mut w);
        assert_eq!(w.name(1), "Rosalie");
    }

    #[test]
    fn the_letters_wrap_and_a_name_holds_so_many() {
        let mut t = Typing::new(String::new());
        t.way(0, -1);
        assert_eq!(t.at, (0, 9));
        t.way(-1, 0);
        assert_eq!(t.at, (KEYS_ROW, 9));
        t.way(0, -1);
        assert_eq!(last_row_key(t.at.1), DELETE);
        t.way(0, -1);
        assert_eq!(last_row_key(t.at.1), SPACE);
        t.way(0, -1);
        assert_eq!(last_row_key(t.at.1), SHIFT);
        t.way(0, -1);
        assert_eq!(last_row_key(t.at.1), DONE);
        t.way(0, 1);
        assert_eq!(last_row_key(t.at.1), SHIFT);
        for _ in 0..40 {
            t.add('a');
        }
        assert_eq!(t.text.chars().count(), NAME_MAX);
        let mut t = Typing::new("Jo".into());
        t.add(' ');
        t.add(' ');
        assert_eq!((t.text.as_str(), t.capitals), ("Jo ", true), "one space, then a capital");
        t.add('A');
        assert!(!t.capitals);
        for _ in 0..9 {
            t.delete();
        }
        assert_eq!((t.text.as_str(), t.capitals), ("", true));
        assert_eq!(Typing::new(String::new()).letter(KEYS_ROW, 0), None);
    }

    #[test]
    fn the_people_and_the_rows_go_round() {
        let mut w = Fake::default();
        let mut m = Menu::new(1);
        m.press(Press::Left, &mut w);
        assert_eq!(m.person, COUNT);
        m.press(Press::Right, &mut w);
        assert_eq!(m.person, 1);
        m.press(Press::Up, &mut w);
        assert_eq!(m.row, QUIT);
        // (Quit asks, with the focus on staying)
        m.press(Press::Confirm, &mut w);
        assert_eq!((m.page, m.yes), (Page::Quit, false));
        m.press(Press::Confirm, &mut w);
        assert_eq!((m.page, m.end), (Page::Main, None));
        presses(&mut m, &mut w, &[Press::Confirm, Press::Down, Press::Confirm]);
        assert_eq!(m.end, Some(End::Quit));
    }

    #[test]
    fn the_switch_2_layout_is_two_presses_away() {
        let mut w = Fake::default();
        let mut m = Menu::new(1);
        presses(&mut m, &mut w, &[Press::Triangle, Press::Right]);
        assert_eq!((m.page, w.values.get(LAYOUT)), (Page::Settings, Some(&SWITCH_2)));
        m.press(Press::Right, &mut w);
        assert_eq!(w.values.get(LAYOUT), Some(&PLAYSTATION));
        m.press(Press::Back, &mut w);
        assert_eq!(m.page, Page::Main);
    }

    #[test]
    fn a_range_stops_at_its_ends_and_a_pick_goes_round() {
        let of = |k: &str| rows().find(|r| r.key == k).unwrap();
        let volume = of("volume");
        assert_eq!(stepped(volume, 100, 1), 100);
        assert_eq!(stepped(volume, 100, -1), 95);
        assert_eq!(stepped(volume, 0, -1), 0);
        let res = of("resolution");
        assert_eq!(stepped(res, 1, 1), 4, "from 100 % on to 50 %");
        assert_eq!(stepped(res, 2, -1), 3);
        assert_eq!((stepped(res, 0, 1), stepped(res, 0, -1)), (4, 1), "a value with no word here");
        assert_eq!((word(res, 2).as_str(), word(volume, 35).as_str()), ("75 %", "35 %"));
        assert_eq!(word(of(LAYOUT), 1), "Xbox / PC", "the options menu's word for a value not offered here");
        assert_eq!(word(res, 99), "Custom");
    }

    #[test]
    fn reset_asks_first() {
        let mut w = Fake::default();
        w.values.insert("volume".into(), 10);
        let mut m = Menu::new(1);
        presses(&mut m, &mut w, &[Press::Triangle, Press::Up, Press::Confirm]);
        assert_eq!((m.page, w.resets), (Page::Reset, 0));
        m.press(Press::Confirm, &mut w);
        assert_eq!((m.page, w.resets), (Page::Settings, 0));
        presses(&mut m, &mut w, &[Press::Confirm, Press::Left, Press::Confirm]);
        assert_eq!((m.page, w.resets, w.values.len()), (Page::Settings, 1, 0));
    }

    #[test]
    fn a_held_button_is_one_press_then_repeats_when_it_is_a_way() {
        let mut p = Pads::default();
        let (down, cross) = (1 << pad::DOWN, 1 << pad::SOUTH);
        assert!(p.step(cross, 0).is_empty(), "held as the menu comes up");
        assert!(p.step(cross, 100 * MS).is_empty());
        assert!(p.step(0, 200 * MS).is_empty());
        assert_eq!(p.step(cross, 300 * MS), vec![pad::SOUTH]);
        assert!(p.step(cross, 5000 * MS).is_empty(), "no repeats of a button that acts");
        assert_eq!(p.step(down, 5100 * MS), vec![pad::DOWN]);
        assert!(p.step(down, 5400 * MS).is_empty());
        assert_eq!(p.step(down, 5450 * MS), vec![pad::DOWN]);
        assert!(p.step(down, 5500 * MS).is_empty());
        assert_eq!(p.step(down, 5540 * MS), vec![pad::DOWN]);
        assert!(p.step(0, 5700 * MS).is_empty());
        // (a second held: 30 a second past 1.5 s)
        assert_eq!(p.step(down, 6000 * MS), vec![pad::DOWN]);
        let many = (1..=120).filter(|i| !p.step(down, (6000 + i * 16) * MS).is_empty()).count();
        assert!((18..=30).contains(&many), "{many}");
    }

    #[test]
    fn the_confirming_button_is_the_games_a() {
        assert_eq!(press_of(pad::SOUTH, false), Some(Press::Confirm));
        assert_eq!(press_of(pad::EAST, false), Some(Press::Back));
        assert_eq!(press_of(pad::EAST, true), Some(Press::Confirm));
        assert_eq!(press_of(pad::SOUTH, true), Some(Press::Back));
        assert_eq!(press_of(5, false), None);
    }

    /// The buttons' places are the host's (gpu/vk/vk_api.h).
    #[test]
    fn the_buttons_are_the_hosts() {
        let api = include_str!("../../../../../gpu/vk/vk_api.h");
        let from = api.find("enum { HOS_PAD_SOUTH").expect("the host's list");
        let list: Vec<&str> =
            api[from + 7..from + api[from..].find("HOS_PAD_N,").unwrap()].split(',').map(str::trim).collect();
        for (name, at) in [
            ("HOS_PAD_SOUTH", pad::SOUTH),
            ("HOS_PAD_EAST", pad::EAST),
            ("HOS_PAD_WEST", pad::WEST),
            ("HOS_PAD_NORTH", pad::NORTH),
            ("HOS_PAD_START", pad::START),
            ("HOS_PAD_LSHOULDER", pad::L1),
            ("HOS_PAD_RSHOULDER", pad::R1),
            ("HOS_PAD_UP", pad::UP),
            ("HOS_PAD_DOWN", pad::DOWN),
            ("HOS_PAD_LEFT", pad::LEFT),
            ("HOS_PAD_RIGHT", pad::RIGHT),
        ] {
            assert_eq!(list.iter().position(|n| *n == name), Some(at as usize), "{name}");
        }
    }

    /// Each row is a setting of the mod it names (`game/mods/<of>/mod.toml`), kept in the settings file, its default and
    /// each of its values that mod's.
    #[test]
    fn the_rows_are_the_mods_settings() {
        let mods = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../mods");
        for r in rows().filter(|r| r.kind != Kind::Reset) {
            let file = std::fs::read_to_string(mods.join(r.of).join("mod.toml")).unwrap_or_else(|e| panic!("{}: {e}", r.of));
            let manifest: toml::Table = file.parse().unwrap();
            let settings = manifest["settings"].as_array().unwrap();
            let of = settings.iter().find(|s| s["id"].as_str() == Some(r.key));
            let s = of.unwrap_or_else(|| panic!("{} is a setting of {}", r.key, r.of));
            let int = |k: &str| s.get(k).and_then(|v| v.as_integer().or_else(|| v.as_bool().map(i64::from)));
            assert_eq!(s["store"].as_str(), Some("options"), "{}: kept in the settings file", r.key);
            assert_eq!(int("default").unwrap_or(0), r.default, "{}: its default", r.key);
            assert!(s.get("first").is_none(), "{}: a choice's line is its place in the list", r.key);
            match (s["type"].as_str().unwrap(), r.kind) {
                ("toggle", Kind::Pick(of)) => assert_eq!(of.iter().map(|v| v.0).collect::<Vec<_>>(), [0, 1], "{}", r.key),
                ("choice", Kind::Pick(of)) => {
                    let n = s["options"].as_array().unwrap().len();
                    for (v, w) in of {
                        assert!(usize::try_from(*v).is_ok_and(|v| v < n), "{}: {w}", r.key);
                    }
                }
                ("slider", Kind::Range(lo, hi, by)) => {
                    assert_eq!((int("min"), int("max"), int("step")), (Some(lo), Some(hi), Some(by)), "{}", r.key);
                }
                (kind, _) => panic!("{}: a {kind}", r.key),
            }
        }
    }
}
