//! The PS5's start menu, before the game's first instruction: who plays (each with saves of their own, and a name), a few
//! settings, Play and Quit. The renderer shows it once it has started (`gpu/vk/vk_main.cpp` `start_menu_shown`): for
//! each present it asks [`game_start_menu`] with the controller's buttons, and goes on with the game once the menu is
//! over. What the buttons do is in [`logic`], how it looks in [`crate::screens::launcher`]; here are what is behind the
//! rows ([`Real`]: the settings file, the people's file, their saves), the menu's coming and going, and its ways out
//! when it cannot be seen or used.
//!
//! No start may end at this screen. The game starts by itself with the one who played last when the menu is not drawn
//! within [`UNSEEN`], and when no button was pressed for [`IDLE`] (said on the screen for its last seconds): a
//! controller that is not read here would leave no other way on. `HOOKSHOT_PS5_LAUNCHER=0` leaves the menu out, `=1`
//! shows it off the PS5 too.

pub mod logic;

use core::ffi::c_int;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, PoisonError};

use api::people::COUNT;
use api::settings::OptionsFile as _;
use logic::{End, LAYOUT, Menu, PLAYSTATION, Page, Row, SWITCH_2, World};

use crate::console::CONSOLE;
use crate::people::N;
use crate::screens::launcher::{self, Art, Person, View};
use crate::settings_now::DocOptions;

const SWITCH: &str = "HOOKSHOT_PS5_LAUNCHER";

/// [`game_start_menu`]'s answers.
const PLAY: c_int = 0;
const UP: c_int = 1;
const QUIT: c_int = 2;

const MS: i64 = 1_000_000;
/// The menu not drawn for so long after it came up: the game starts without it.
const UNSEEN: i64 = 5_000 * MS;
/// No button pressed for so long: the game starts by itself.
const IDLE: i64 = 60_000 * MS;
/// The seconds of [`IDLE`] that the screen counts.
const COUNTED: i64 = 15;
/// The fade in, and out to the PS5's home screen.
const FADE: i64 = 450 * MS;
/// "Loading" stands at least so long before the game goes on (so the last pictures presented all have it).
const LOADING: i64 = 250 * MS;
/// Buttons still held then are waited for so long, that the game does not take the menu's last press as its own.
const LET_GO: i64 = 1_000 * MS;

/// The title's picture as the menu shows it: `assets/ps5/grapnel-next/pic0.dds`'s, 2560 x 1440.
static ART_PNG: &[u8] = include_bytes!("../../../../assets/ps5/grapnel-next/start-menu.png");

static MENU: Mutex<Option<Running>> = Mutex::new(None);
/// The menu was in a picture the UI made ([`drawn`]).
static DRAWN: AtomicBool = AtomicBool::new(false);

fn menu() -> MutexGuard<'static, Option<Running>> {
    MENU.lock().unwrap_or_else(PoisonError::into_inner)
}

/// The menu while it is up.
struct Running {
    menu: Menu,
    pads: logic::Pads,
    saves: Saves,
    art: Arc<OnceLock<Art>>,
    /// The first step's time, ns (`None`: none yet), and the last one's.
    began: Option<i64>,
    at: i64,
    /// A button was pressed: the menu is used, and stays.
    used: bool,
    /// When the menu was over.
    ended: Option<i64>,
    /// The page the focus was last on: it moves within a page and jumps to another.
    page: Page,
    view: View,
}

/// Each person's saves: how many, and when the newest was written (seconds since the epoch, 0: not known).
type Saves = [(usize, u64); N];

/// What is behind the rows on a real start.
struct Real<'a> {
    options: Arc<DocOptions>,
    saves: &'a Saves,
}

/// A line's number: a toggle's may be a word.
fn number(text: &str) -> Option<i64> {
    match text.trim() {
        "true" | "on" => Some(1),
        "false" | "off" => Some(0),
        t => t.parse().ok(),
    }
}

impl World for Real<'_> {
    fn value(&self, row: &Row) -> i64 {
        match (row.key, self.options.line(row.key).as_deref().and_then(number).unwrap_or(row.default)) {
            // (the same four buttons under the options menu's other names, Nintendo and Xbox / PC: Switch 2 is Nintendo there
            // once another button, Sprint's, is not the pad's own)
            (LAYOUT, 0) => SWITCH_2,
            (LAYOUT, 1) => PLAYSTATION,
            (_, value) => value,
        }
    }

    fn set(&mut self, row: &Row, value: i64) {
        // (the button layout leaves the icons as they are: the options menu's own row turns them to the Switch's with the
        // Switch's layout, but the controller here is a PlayStation one, and its icons follow the layout)
        let icons = (row.key == LAYOUT).then(|| self.options.line("button_prompts").unwrap_or_else(|| "0".to_owned()));
        self.options.owned_by(row.key, &format!("system/{}", row.of));
        self.options.set_line(row.key, &value.to_string());
        if let Some(icons) = icons {
            self.options.set_line("button_prompts", &icons);
            // (Switch 2 gives every button its own input back: the left stick's press too, which is Sprint's while it is on)
            if self.options.sprint_on() {
                self.options.change_binds(|t| t.sprint_layout(true));
            }
        }
    }

    fn reset(&mut self) {
        self.options.reset_all();
    }

    fn name(&self, person: u32) -> String {
        let people = crate::people::now();
        person.checked_sub(1).and_then(|p| people.names.get(p as usize).cloned()).unwrap_or_default()
    }

    fn set_name(&mut self, person: u32, name: &str) {
        crate::people::set_name(person, name);
    }

    fn has_saves(&self, person: u32) -> bool {
        person.checked_sub(1).and_then(|p| self.saves.get(p as usize)).is_some_and(|s| s.0 > 0)
    }
}

impl Real<'_> {
    /// Whether the right face button is A in the game: what confirms in the menu.
    fn east(&self) -> bool {
        // (the layout that follows the controller: the PS5 has one kind, known here before it is found)
        let layout = self.options.line(LAYOUT).as_deref().and_then(number).unwrap_or(PLAYSTATION);
        if CONSOLE && layout == PLAYSTATION {
            return false;
        }
        self.options.with_binds(|t| {
            t.slots().pad.get(binds::control::A).and_then(|p| p.first()).is_some_and(|p| i64::from(*p) == i64::from(logic::pad::EAST))
        })
    }
}

/// How long ago `then` was at `now` (seconds since the epoch), in words.
#[must_use]
pub fn ago(now: u64, then: u64) -> String {
    if then == 0 {
        return "some time ago".to_owned();
    }
    let s = now.saturating_sub(then);
    let of = |n: u64, one: &str, many: &str| if n <= 1 { one.to_owned() } else { format!("{n} {many} ago") };
    match s {
        0..90 => "just now".to_owned(),
        90..3_600 => of(s / 60, "a minute ago", "minutes"),
        3_600..86_400 => of(s / 3_600, "an hour ago", "hours"),
        86_400..172_800 => "yesterday".to_owned(),
        172_800..1_209_600 => of(s / 86_400, "yesterday", "days"),
        1_209_600..5_184_000 => of(s / 604_800, "a week ago", "weeks"),
        5_184_000..63_072_000 => of(s / 2_592_000, "a month ago", "months"),
        _ => of(s / 31_536_000, "a year ago", "years"),
    }
}

/// The people's saves in the run's saves folder.
fn saves_now() -> Saves {
    let root = host_sys::paths::dir(host_sys::paths::Dir::Saves).unwrap_or_default();
    let mut out = Saves::default();
    for (s, person) in out.iter_mut().zip(1..=COUNT) {
        *s = api::save_start::saves_of(&root, &api::people::folder(person));
    }
    out
}

/// The start's part, at `game_init`: the people read (on the PS5 always: the one who played last plays when the menu is
/// left out), and the menu made ready to come up.
pub fn prepare() {
    let shown = match host_sys::paths::switch(SWITCH).as_deref().map(str::trim) {
        Some("0") => false,
        Some("1") => true,
        _ => CONSOLE,
    };
    if !shown && !CONSOLE {
        return;
    }
    crate::people::open(crate::settings_now::opened().and_then(|o| o.beside(crate::people::FILE)));
    if !shown {
        host_sys::log::info(&format!("start menu: left out ({SWITCH})"));
        return;
    }
    // (the picture unpacked beside the start, which does not wait for it: the menu comes up on its dark ground first)
    let art = Arc::new(OnceLock::new());
    let to = Arc::clone(&art);
    let made = std::thread::Builder::new().name("ls-start-art".into()).spawn(move || {
        host_sys::run::thread_background();
        match content::assets::png::decode_rgba(ART_PNG, 4096) {
            Ok(i) => {
                let _ = to.set(Art { width: i.width, height: i.height, rgba: Arc::from(i.rgba) });
            }
            Err(e) => host_sys::log::warn(&format!("start menu: its picture: {e}")),
        }
    });
    if let Err(e) = made {
        host_sys::log::warn(&format!("start menu: its picture is left out: {e}"));
    }
    DRAWN.store(false, Ordering::Release);
    *menu() = Some(Running::new(api::people::active(), saves_now(), art));
}

/// What the menu shows now and its picture, `None` when it is not up: each present's (`crate::ui`).
#[must_use]
pub fn shown() -> Option<(View, Option<Art>)> {
    menu().as_ref().filter(|r| r.began.is_some()).map(|r| (r.view.clone(), r.art.get().cloned()))
}

/// A picture the UI made has the menu in it (`crate::ui`).
pub fn drawn() {
    DRAWN.store(true, Ordering::Release);
}

/// One step of the menu: `buttons` the controller's down now (`1 << HOS_PAD_*`, the left stick as the D-pad), `now_ns` the
/// host's clock. 1: it is up, present it and ask again. 0: the game goes on (also when there is no menu). 2: the
/// player quits. The thread that presents, before the game's first instruction.
#[unsafe(no_mangle)]
pub extern "C" fn game_start_menu(buttons: u32, now_ns: i64) -> c_int {
    let mut held = menu();
    let Some(options) = crate::settings_now::opened() else {
        *held = None;
        return PLAY;
    };
    let Some(r) = held.as_mut() else { return PLAY };
    let saves = r.saves;
    let mut world = Real { options, saves: &saves };
    let east = world.east();
    let was = r.ended.is_some();
    let out = r.step(buttons, now_ns, east, DRAWN.load(Ordering::Acquire), &mut world);
    if !was && r.menu.end == Some(End::Play) {
        // (before the "Loading" that stands a moment: the settings are on their way to the disk meanwhile)
        crate::people::choose(r.menu.person);
        crate::settings_now::played();
        crate::runtime::arm_title_skip_again();
        host_sys::log::info(&format!(
            "start menu: person {} plays, {:.1} s after it came up",
            r.menu.person,
            seconds(now_ns - r.began.unwrap_or(now_ns))
        ));
    } else if !was && r.menu.end == Some(End::Quit) {
        host_sys::log::info("start menu: the player quits");
    }
    if out != UP {
        *held = None;
    }
    if out == QUIT {
        // (the title closes next, and its writer starts half a second after a change: what was changed last is written first,
        // here, the picture black by now)
        crate::settings_now::flush();
        crate::people::flush();
    }
    out
}

#[allow(clippy::cast_precision_loss, reason = "for the log")]
fn seconds(ns: i64) -> f64 {
    ns as f64 / 1e9
}

impl Running {
    fn new(person: u32, saves: Saves, art: Arc<OnceLock<Art>>) -> Self {
        Self {
            menu: Menu::new(person),
            pads: logic::Pads::default(),
            saves,
            art,
            began: None,
            at: 0,
            used: false,
            ended: None,
            page: Page::Main,
            view: View::default(),
        }
    }

    fn step(&mut self, buttons: u32, now: i64, east: bool, drawn: bool, w: &mut dyn World) -> c_int {
        let began = *self.began.get_or_insert(now);
        let first = began == now && self.at == 0;
        #[allow(clippy::cast_precision_loss, reason = "a frame's time")]
        let dt = ((now - self.at).clamp(0, 100 * MS)) as f32 / 1e9;
        self.at = now;
        let up = now - began;
        if self.ended.is_none() {
            for b in self.pads.step(buttons, now) {
                self.used = true;
                if let Some(p) = logic::press_of(b, east) {
                    self.menu.press(p, w);
                }
            }
            if self.menu.end.is_none() {
                if !drawn && up >= UNSEEN {
                    host_sys::log::warn("start menu: it could not be drawn: the game starts with the one who played last");
                    self.menu.end = Some(End::Play);
                } else if !self.used && up >= IDLE {
                    host_sys::log::info("start menu: no button pressed: the game starts by itself");
                    self.menu.end = Some(End::Play);
                }
            }
            if self.menu.end.is_some() {
                self.ended = Some(now);
            }
        }
        self.look(now, dt, first, east, w);
        let Some(ended) = self.ended else { return UP };
        let since = now - ended;
        match self.menu.end {
            Some(End::Quit) if since < FADE => UP,
            Some(End::Quit) => QUIT,
            _ if since < LOADING || (buttons != 0 && since < LET_GO) => UP,
            _ => PLAY,
        }
    }

    /// The view for the next present.
    fn look(&mut self, now: i64, dt: f32, first: bool, east: bool, w: &dyn World) {
        let m = &self.menu;
        let clock = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs());
        let people = (1..=COUNT)
            .zip(self.saves)
            .map(|(person, (saves, time))| {
                let name = w.name(person);
                Person {
                    named: !name.is_empty(),
                    name: if name.is_empty() { format!("Player {person}") } else { name },
                    saves,
                    ago: if saves == 0 { String::new() } else { ago(clock, time) },
                }
            })
            .collect();
        let values: Vec<i64> = logic::rows().map(|r| w.value(r)).collect();
        let words = logic::rows().zip(&values).map(|(r, v)| logic::word(r, *v)).collect();
        let since = self.began.map_or(0, |b| now - b);
        let left = (IDLE - since + 999 * MS) / (1_000 * MS);
        let fade = match (m.end, self.ended) {
            (Some(End::Quit), Some(e)) => dark((now - e).clamp(0, FADE)),
            _ => dark(FADE - since.clamp(0, FADE)),
        };
        let mut v = View {
            page: m.page,
            people,
            person: m.person as usize - 1,
            row: m.row,
            yes: m.yes,
            typing: m.typing.clone(),
            values,
            words,
            setting: m.setting,
            scroll: self.view.scroll,
            focus: self.view.focus,
            east,
            count: (!self.used && self.ended.is_none() && left <= COUNTED).then(|| u32::try_from(left).unwrap_or(0)),
            loading: m.end == Some(End::Play),
            fade,
        };
        let to = launcher::focus(&v);
        let scroll = launcher::scrolled(v.setting, v.scroll);
        // (a fifth of a second to where it goes, most of it at once)
        let share = if first || self.page != m.page { 1.0 } else { 1.0 - (-dt * 24.0).exp() };
        for (x, to) in v.focus.iter_mut().zip(to) {
            *x = towards(*x, to, share);
        }
        v.scroll = towards(v.scroll, scroll, share);
        self.page = m.page;
        self.view = v;
    }
}

fn towards(x: f32, to: f32, share: f32) -> f32 {
    if (to - x).abs() < 0.4 { to } else { x + (to - x) * share }
}

/// The black for `left` of [`FADE`]: eased.
fn dark(left: i64) -> u8 {
    #[allow(clippy::cast_precision_loss, reason = "a share")]
    let share = left as f32 / FADE as f32;
    #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss, reason = "0 to 255")]
    let a = (share * share * 255.0).clamp(0.0, 255.0) as u8;
    a
}

#[cfg(test)]
mod tests {
    use super::*;
    use logic::pad;

    /// The rows' own values, no file.
    #[derive(Default)]
    struct Plain {
        names: [String; N],
        saves: Saves,
    }
    impl World for Plain {
        fn value(&self, row: &Row) -> i64 {
            row.default
        }
        fn set(&mut self, _: &Row, _: i64) {}
        fn reset(&mut self) {}
        fn name(&self, person: u32) -> String {
            self.names[person as usize - 1].clone()
        }
        fn set_name(&mut self, person: u32, name: &str) {
            self.names[person as usize - 1] = name.to_owned();
        }
        fn has_saves(&self, person: u32) -> bool {
            self.saves[person as usize - 1].0 > 0
        }
    }

    fn running() -> (Running, Plain) {
        let saves = [(3, 100), (0, 0), (0, 0), (0, 0)];
        (Running::new(1, saves, Arc::default()), Plain { saves, ..Plain::default() })
    }

    /// Steps of 16 ms from `from` ms while `buttons`, until the answer is not 1 or `to` ms: the answer and the time.
    fn run(r: &mut Running, w: &mut Plain, from: i64, to: i64, buttons: u32, drawn: bool) -> (c_int, i64) {
        let mut t = from;
        while t < to {
            let out = r.step(buttons, t * MS, false, drawn, w);
            if out != UP {
                return (out, t);
            }
            t += 16;
        }
        (UP, t)
    }

    #[test]
    fn play_shows_loading_then_goes_on_once_the_button_is_let_go() {
        let (mut r, mut w) = running();
        assert_eq!(run(&mut r, &mut w, 1, 2_000, 0, true).0, UP);
        assert_eq!(r.view.fade, 0, "faded in");
        let (out, t) = run(&mut r, &mut w, 2_000, 2_400, 1 << pad::SOUTH, true);
        assert_eq!((out, r.view.loading), (UP, true), "held: still up");
        let (out, t2) = run(&mut r, &mut w, t, 4_000, 0, true);
        assert_eq!(out, PLAY);
        assert!(t2 - t < 50, "let go: at once");
        // (never let go: a second at the most)
        let (mut r, mut w) = running();
        run(&mut r, &mut w, 1, 1_000, 0, true);
        let (out, t) = run(&mut r, &mut w, 1_000, 9_000, 1 << pad::SOUTH, true);
        assert_eq!(out, PLAY);
        assert!((1_900..2_100).contains(&t), "{t}");
    }

    #[test]
    fn a_menu_nobody_sees_or_uses_starts_the_game() {
        let (mut r, mut w) = running();
        let (out, t) = run(&mut r, &mut w, 1, 20_000, 0, false);
        assert_eq!(out, PLAY);
        assert!((5_000..5_600).contains(&t), "not drawn: {t}");
        let (mut r, mut w) = running();
        let (out, t) = run(&mut r, &mut w, 1, 90_000, 0, true);
        assert_eq!(out, PLAY);
        assert!((60_000..60_600).contains(&t), "not used: {t}");
        assert_eq!(r.menu.person, 1);
        // (one press, and it stays)
        let (mut r, mut w) = running();
        run(&mut r, &mut w, 1, 50_000, 0, true);
        assert!(r.view.count.is_some_and(|n| n <= 11), "{:?}", r.view.count);
        run(&mut r, &mut w, 50_000, 50_100, 1 << pad::DOWN, true);
        assert_eq!(r.view.count, None);
        assert_eq!(run(&mut r, &mut w, 50_100, 200_000, 0, true).0, UP);
    }

    #[test]
    fn quitting_fades_out_first() {
        let (mut r, mut w) = running();
        run(&mut r, &mut w, 1, 1_000, 0, true);
        let mut t = 1_000;
        for b in [pad::UP, pad::SOUTH, pad::DOWN, pad::SOUTH] {
            t = run(&mut r, &mut w, t, t + 60, 1 << b, true).1;
            if r.menu.end.is_none() {
                t = run(&mut r, &mut w, t, t + 60, 0, true).1;
            }
        }
        assert_eq!(r.menu.end, Some(End::Quit));
        let (out, t2) = run(&mut r, &mut w, t, t + 3_000, 0, true);
        assert_eq!(out, QUIT);
        assert!(t2 - t < 500);
        assert!(r.view.fade > 200, "{}", r.view.fade);
    }

    #[test]
    fn the_focus_gets_there() {
        let (mut r, mut w) = running();
        run(&mut r, &mut w, 1, 1_000, 0, true);
        run(&mut r, &mut w, 1_000, 1_050, 1 << pad::DOWN, true);
        assert_ne!(r.view.focus, launcher::focus(&r.view), "on its way");
        run(&mut r, &mut w, 1_050, 1_500, 0, true);
        assert_eq!(r.view.focus, launcher::focus(&r.view));
        assert_eq!(r.view.row, logic::NAME);
    }

    /// The rows on a settings file, as a real start has them.
    fn real(text: &str) -> Real<'static> {
        static NONE: Saves = [(0, 0); N];
        let doc = DocOptions::from_file(text, None, crate::options_store::area_decls(), &[]);
        Real { options: Arc::new(doc), saves: &NONE }
    }

    /// The next start's, of the file that `w` leaves.
    fn next(w: &Real<'_>) -> Real<'static> {
        real(&w.options.file_text())
    }

    fn row_of(key: &str) -> &'static Row {
        logic::rows().find(|r| r.key == key).unwrap()
    }

    /// A DualSense, alone with the stand-in host.
    fn dualsense() -> MutexGuard<'static, ()> {
        let one = crate::settings_now::FAKE_LINK.lock().unwrap_or_else(PoisonError::into_inner);
        host_sys::fake::set_pad_device(3);
        one
    }

    /// Another value of the row than it has.
    fn other(r: &Row, value: i64) -> i64 {
        let up = logic::stepped(r, value, 1);
        if up == value { logic::stepped(r, value, -1) } else { up }
    }

    #[test]
    fn every_row_is_saved_and_read_at_the_next_start() {
        let _one = dualsense();
        for r in logic::rows().filter(|r| !r.key.is_empty()) {
            let mut w = real("");
            assert_eq!(w.value(r), r.default, "{}", r.key);
            let to = other(r, r.default);
            assert_ne!(to, r.default, "{}", r.key);
            w.set(r, to);
            assert_eq!(w.value(r), to, "{}", r.key);
            let text = w.options.file_text();
            assert!(text.contains(&format!("[\"system/{}\"]", r.of)), "{}: under its own mod: {text}", r.key);
            let mut n = next(&w);
            assert_eq!(n.value(r), to, "{}: {text}", r.key);
            n.set(r, r.default);
            assert_eq!(next(&n).value(r), r.default, "{}: and back", r.key);
        }
    }

    #[test]
    fn switch_2_has_a_on_the_right_and_leaves_the_icons_and_sprint() {
        use binds::{Set, control, pad as on};
        let _one = dualsense();
        let at = |w: &Real<'_>, b: usize| w.options.with_binds(|t| t.binding(Set::Pad, b, 0));
        let faces = |w: &Real<'_>| [control::A, control::B, control::X, control::Y].map(|b| at(w, b));
        let (layout, icons, sprint) = (row_of(LAYOUT), row_of("button_prompts"), row_of("sprint"));
        let playstation = [on::SOUTH, on::EAST, on::WEST, on::NORTH];
        let switch = [on::EAST, on::SOUTH, on::NORTH, on::WEST];
        for sprinting in [0, 1] {
            let mut w = real("");
            assert_eq!((faces(&w), w.east(), w.value(layout)), (playstation, false, PLAYSTATION));
            w.set(sprint, sprinting);
            // (round twice, each step after a restart too)
            for _ in 0..2 {
                for (to, want) in [(SWITCH_2, switch), (PLAYSTATION, playstation)] {
                    w.set(layout, to);
                    for w in [&w, &next(&w)] {
                        assert_eq!((faces(w), w.value(layout)), (want, to), "sprint {sprinting}");
                        assert_eq!(w.east(), to == SWITCH_2, "what confirms in the menu is A in the game");
                        assert_eq!(w.value(icons), 0, "a PlayStation's icons");
                        let press = if sprinting == 1 { control::SPRINT } else { control::LS };
                        assert_eq!(at(w, press), 7, "the left stick's press, sprint {sprinting}");
                    }
                }
            }
            // (Sprint turned on and off after the layout: the layout is still the one chosen)
            w.set(layout, SWITCH_2);
            for turned in [1 - sprinting, sprinting] {
                w.set(sprint, turned);
                assert_eq!((faces(&w), w.value(layout)), (switch, SWITCH_2), "sprint {turned}");
                assert_eq!(next(&w).value(layout), SWITCH_2);
            }
        }
        // (icons chosen stay chosen)
        let mut w = real("");
        w.set(icons, 1);
        w.set(layout, SWITCH_2);
        w.set(layout, PLAYSTATION);
        assert_eq!(w.value(icons), 1);
    }

    #[test]
    fn reset_puts_every_row_back() {
        let _one = dualsense();
        let mut w = real("");
        let fresh = w.options.file_text();
        for r in logic::rows().filter(|r| !r.key.is_empty()) {
            w.set(r, other(r, r.default));
        }
        assert_ne!(w.options.file_text(), fresh);
        w.reset();
        for r in logic::rows().filter(|r| !r.key.is_empty()) {
            assert_eq!(w.value(r), r.default, "{}", r.key);
        }
        assert!(!w.east());
        assert_eq!(w.options.file_text(), fresh, "as a file with nothing chosen");
    }

    #[test]
    fn a_time_in_words() {
        let d = 86_400;
        for (s, t) in [
            (0, "just now"),
            (89, "just now"),
            (100, "a minute ago"),
            (1_200, "20 minutes ago"),
            (4_000, "an hour ago"),
            (7_300, "2 hours ago"),
            (d + 5, "yesterday"),
            (3 * d, "3 days ago"),
            (15 * d, "2 weeks ago"),
            (70 * d, "2 months ago"),
            (800 * d, "2 years ago"),
        ] {
            assert_eq!(ago(10_000_000_000, 10_000_000_000 - s), t, "{s} s");
        }
        assert_eq!(ago(100, 200), "just now", "a clock set back");
        assert_eq!(ago(100, 0), "some time ago");
    }
}
