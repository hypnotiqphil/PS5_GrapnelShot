//! The engine's screens drawn on the CPU (game-ui's reference renderer) into PNGs, to look at without a game:
//! `cargo run -p longshot-game --example screens_png -- <dir>` writes startup.png, startup_nobar.png, startup_end.png,
//! menu_frame.png, menu_frame_compact.png, menu_frame_pad.png (the pad's glyphs), menu_frame_pad_de.png,
//! menu_frame_typing.png, menu_frame_starting.png and the PS5's start menu's pages (start_menu*.png) at 1920x1080.

#![allow(clippy::cast_precision_loss, reason = "a window's size")]

use std::time::{Duration, Instant};

use game_ui::core::{Core, Msg};
use game_ui::input::Input;
use host_sys::settings_link::LsStartupView;
use longshot_game::screens::launcher::{self, Art, Launcher, Person, View};
use longshot_game::screens::menu_frame::{FrameIn, MenuFrame};
use longshot_game::screens::startup::Startup;
use longshot_game::start_menu::logic::{self, Page, Typing};

const W: u32 = 1920;
const H: u32 = 1080;

fn put(to: &mut [u8], t: &str) {
    to[..t.len()].copy_from_slice(t.as_bytes());
}

fn shoot(msgs: Vec<Msg>, glyphs: u32, path: &std::path::Path) {
    let mut core = Core::new();
    for m in msgs {
        core.apply(m);
    }
    // (every frame's texture changes taken, as a renderer does: an image goes up in the frame that first names it)
    let mut tex = game_ui::reference::Textures::default();
    let mut frame = None;
    for _ in 0..4 {
        if let Some(f) = core.tick(&Input { dt: 1.0 / 60.0, glyphs, ..Input::default() }, W, H) {
            tex.take(&f);
            frame = Some(f);
        }
    }
    let f = frame.expect("a frame");
    let pic = game_ui::reference::render(&f, &tex);
    std::fs::write(path, pic.png()).expect("the PNG written");
    println!("{}", path.display());
}

/// The PS5's start menu, page by page.
fn start_menu(dir: &std::path::Path) {
    static PICTURE: &[u8] = include_bytes!("../../../../assets/ps5/grapnel-next/start-menu.png");
    let p = content::assets::png::decode_rgba(PICTURE, 4096).expect("the start menu's picture");
    let art = Art { width: p.width, height: p.height, rgba: std::sync::Arc::from(p.rgba) };
    let person = |name: &str, named: bool, saves: usize, ago: &str| Person { name: name.into(), named, saves, ago: ago.into() };
    let people = vec![
        person("Phillip", true, 3, "2 hours ago"),
        person("Ashley", true, 1, "yesterday"),
        person("Player 3", false, 0, ""),
        person("Player 4", false, 0, ""),
    ];
    let first = vec![
        person("Player 1", false, 3, "20 minutes ago"),
        person("Player 2", false, 0, ""),
        person("Player 3", false, 0, ""),
        person("Player 4", false, 0, ""),
    ];
    let values = |layout: i64| -> Vec<i64> {
        logic::rows()
            .map(|r| match r.key {
                logic::LAYOUT => layout,
                "resolution" => 2,
                _ => r.default,
            })
            .collect()
    };
    let last = logic::rows().count() - 1;
    let main = View { people, values: values(logic::PLAYSTATION), ..View::default() };
    let typing = |text: &str, at: (usize, usize), capitals: bool| Typing { text: text.into(), at, capitals };
    let pages = [
        ("start_menu.png", main.clone()),
        ("start_menu_first.png", View { people: first, count: Some(9), ..main.clone() }),
        ("start_menu_new_person.png", View { person: 2, row: logic::NAME, ..main.clone() }),
        ("start_menu_name.png", View { page: Page::Name, person: 2, typing: typing("Phi", (1, 1), false), ..main.clone() }),
        ("start_menu_name_done.png", View { page: Page::Name, typing: typing("Maximilian W", (4, 9), true), ..main.clone() }),
        ("start_menu_settings.png", View { page: Page::Settings, values: values(logic::SWITCH_2), east: true, ..main.clone() }),
        ("start_menu_settings_end.png", View { page: Page::Settings, setting: last, ..main.clone() }),
        ("start_menu_settings_volume.png", View { page: Page::Settings, setting: 9, ..main.clone() }),
        ("start_menu_settings_middle.png", View { page: Page::Settings, setting: 4, ..main.clone() }),
        (
            "start_menu_wide_names.png",
            View { people: vec![person("WWWWWWWWWWWW", true, 12, "3 weeks ago"), person("Maximilian W", true, 2, ""), person("Jo", true, 0, ""), person("Player 4", false, 0, "")], ..main.clone() },
        ),
        ("start_menu_quit.png", View { page: Page::Quit, ..main.clone() }),
        ("start_menu_reset.png", View { page: Page::Reset, setting: last, yes: true, ..main.clone() }),
        ("start_menu_loading.png", View { loading: true, ..main }),
    ];
    for (name, mut v) in pages {
        v.words = logic::rows().zip(&v.values).map(|(r, x)| logic::word(r, *x)).collect();
        v.scroll = launcher::scrolled(v.setting, 0.0);
        v.focus = launcher::focus(&v);
        let mut msgs = Vec::new();
        Launcher::default().tick(Some((&v, Some(&art))), &mut |m| msgs.push(m));
        shoot(msgs, 0, &dir.join(name));
    }
}

fn main() {
    let dir = std::path::PathBuf::from(std::env::args().nth(1).unwrap_or_else(|| ".".into()));
    start_menu(&dir);
    let mut v = LsStartupView { on: 1, fraction: 0.32, ..LsStartupView::default() };
    put(&mut v.version, "Nightly 46 \u{b7} 434712bb");
    put(&mut v.run_name, "#2434 l12: the start-up screen on UI");
    put(&mut v.step, "Step 1 of 2");
    put(&mut v.title, "Preparing shaders");
    put(&mut v.pct, "32%");
    put(&mut v.left, "12,345 / 38,809 shaders");
    put(&mut v.right, "about 40 s left");
    put(&mut v.hint, "This happens once after an update.");
    // (as the renderer shows it before the bar is known, and at its end's fade)
    let mut waiting = LsStartupView { fraction: -1.0, pct: [0; 16], left: [0; 128], right: [0; 128], ..v };
    put(&mut waiting.left, "Reading the game's shaders");
    let ending = LsStartupView { fade: 0.6, ..v };
    for (name, view) in [("startup.png", v), ("startup_nobar.png", waiting), ("startup_end.png", ending)] {
        let mut msgs = Vec::new();
        let (mut screen, t0) = (Startup::default(), Instant::now());
        // (twice, a second apart: past its fade in)
        for t in [t0, t0 + Duration::from_secs(1)] {
            screen.tick_at(Some(&view), t, &mut |m| msgs.push(m));
        }
        shoot(msgs, 0, &dir.join(name));
    }
    for (name, typing, hosted, compact, glyphs, lang) in [
        ("menu_frame.png", false, true, false, 0, "en"),
        ("menu_frame_compact.png", false, true, true, 0, "en"),
        ("menu_frame_pad.png", false, true, false, 1, "en"),
        ("menu_frame_pad_de.png", false, true, true, 1, "de"),
        ("menu_frame_typing.png", true, true, false, 0, "en"),
        ("menu_frame_starting.png", false, false, false, 0, "en"),
    ] {
        let mut msgs = Vec::new();
        let f = FrameIn {
            w: W as f32,
            h: H as f32,
            unit: H as f32 / 720.0 * 0.9,
            safe: H as f32 * 0.025,
            hosted,
            label: "Output resolution".into(),
            help: "The size of the picture the game draws, before it is scaled to the window.".into(),
            typing,
            version: "Nightly 46 \u{b7} 434712bb".into(),
            run_name: "#2434 l12".into(),
            lang: lang.into(),
            keys: true,
            compact,
            theme: 0,
            card_radius: None,
            compact_key: Some("Right Shift".into()),
            pad: glyphs != 0,
            dropdown: false,
            hints: Vec::new(),
        };
        MenuFrame::default().tick(Some(f), &mut |m| msgs.push(m));
        shoot(msgs, glyphs, &dir.join(name));
    }
}
