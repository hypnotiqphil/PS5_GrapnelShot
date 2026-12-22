//! The start menu's people (`crate::start_menu`): their names and who played last, kept in `people.toml` beside the
//! settings file. Who plays, and whose saves are whose, is [`api::people`]'s; here are the file, the names, and what the
//! host's account calls ask (`game_person`, `game_person_name`: `host/nn_applet.c`).
//!
//! The file is written by the settings file's writer thread ([`crate::settings_now::wake_writer`]), never by the thread
//! that draws or runs the game: a write that reaches the PS5's disk can take a second.

use core::ffi::{c_char, c_int};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};

use api::people::COUNT;

/// The file's name, in the settings file's folder.
pub const FILE: &str = "people.toml";
/// A name's letters, at most.
pub const NAME_MAX: usize = 12;
/// How many people, as an array's length.
pub const N: usize = COUNT as usize;

const HEADER: &str = "# Who plays Grapnel Shot Next (the start menu writes this file; edit it while the game is closed).\n# The \
                      first person has the saves made before there was a start menu.\n\n";

/// The names (empty: none given) and who played last.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct People {
    /// By person, the first at 0.
    pub names: [String; N],
    /// 1 to [`COUNT`].
    pub last: u32,
}

impl Default for People {
    fn default() -> Self {
        Self { names: Default::default(), last: 1 }
    }
}

/// `text` as a name: its letters, digits, spaces and `- . ' _`, no space at its ends or two in a row, [`NAME_MAX`] at
/// most.
#[must_use]
pub fn clean(text: &str) -> String {
    let mut out = String::new();
    for c in text.chars().filter(|c| c.is_alphanumeric() || " -.'_".contains(*c)) {
        if c == ' ' && (out.is_empty() || out.ends_with(' ')) {
            continue;
        }
        out.push(c);
    }
    let out: String = out.chars().take(NAME_MAX).collect();
    out.trim_end().to_owned()
}

impl People {
    /// The file's `text` read: what is not there, or not as it should be, is as on a first start.
    #[must_use]
    pub fn parse(text: &str) -> Self {
        let mut out = Self::default();
        let Ok(t) = text.parse::<toml::Table>() else { return out };
        if let Some(n) = t.get("last").and_then(toml::Value::as_integer) {
            out.last = api::people::known(u32::try_from(n).unwrap_or(0));
        }
        if let Some(names) = t.get("names").and_then(toml::Value::as_array) {
            for (to, name) in out.names.iter_mut().zip(names) {
                *to = clean(name.as_str().unwrap_or_default());
            }
        }
        out
    }

    /// The file's text.
    #[must_use]
    pub fn text(&self) -> String {
        let mut t = toml::Table::new();
        t.insert("last".to_owned(), toml::Value::Integer(i64::from(self.last)));
        let names = self.names.iter().map(|n| toml::Value::String(n.clone())).collect();
        t.insert("names".to_owned(), toml::Value::Array(names));
        format!("{HEADER}{t}")
    }

    /// `person`'s name (1 to [`COUNT`]), or what they are called without one.
    #[must_use]
    pub fn called(&self, person: u32) -> String {
        match self.names.get(at(person)) {
            Some(n) if !n.is_empty() => n.clone(),
            _ => format!("Player {person}"),
        }
    }
}

/// `person`'s place in [`People::names`] (past its end for a number that is nobody's).
fn at(person: u32) -> usize {
    (person as usize).wrapping_sub(1)
}

struct Store {
    people: People,
    path: Option<PathBuf>,
    /// The file is owed the people as they are now.
    owed: bool,
    /// The last write failed, and the log said so.
    unwritten: bool,
}

static STORE: Mutex<Option<Store>> = Mutex::new(None);

fn store() -> MutexGuard<'static, Option<Store>> {
    STORE.lock().unwrap_or_else(PoisonError::into_inner)
}

/// The people read from `path` (`None`: nowhere to keep them) and the last one chosen again, who plays when the start
/// menu does not show. Once, at `game_init`, on a start that has the start menu.
pub fn open(path: Option<PathBuf>) {
    let people = path.as_deref().and_then(|p| std::fs::read_to_string(p).ok()).map_or_else(People::default, |t| People::parse(&t));
    api::people::choose(people.last);
    host_sys::log::info(&format!(
        "people: person {} plays unless the start menu says another ({} named; {})",
        people.last,
        people.names.iter().filter(|n| !n.is_empty()).count(),
        path.as_deref().map_or_else(|| "kept nowhere".to_owned(), |p| p.display().to_string())
    ));
    *store() = Some(Store { people, path, owed: false, unwritten: false });
}

/// The people as they are now (none opened: as on a first start).
#[must_use]
pub fn now() -> People {
    store().as_ref().map_or_else(People::default, |s| s.people.clone())
}

/// The people changed by `f`; the file is written a moment later when that changed anything.
fn change(f: impl FnOnce(&mut People)) {
    {
        let mut held = store();
        let Some(s) = held.as_mut() else { return };
        let before = s.people.clone();
        f(&mut s.people);
        if s.people == before {
            return;
        }
        s.owed = true;
    }
    crate::settings_now::wake_writer();
}

/// `person` (1 to [`COUNT`]) is called `name` from now on ([`clean`]; empty: no name).
pub fn set_name(person: u32, name: &str) {
    let name = clean(name);
    change(|p| {
        if let Some(n) = p.names.get_mut(at(person)) {
            *n = name;
        }
    });
}

/// `person` plays now, and is the one the next start begins with.
pub fn choose(person: u32) {
    let person = api::people::known(person);
    api::people::choose(person);
    change(|p| p.last = person);
}

/// Writes the file when it is owed one (the settings file's writer thread, the start menu's Quit and the end of the game). One
/// at a time: the end waits for a write that is on its way.
pub fn flush() {
    static WRITING: Mutex<()> = Mutex::new(());
    let _one = WRITING.lock().unwrap_or_else(PoisonError::into_inner);
    let (path, text) = {
        let mut held = store();
        let Some(s) = held.as_mut().filter(|s| s.owed) else { return };
        s.owed = false;
        let Some(path) = s.path.clone() else { return };
        (path, s.people.text())
    };
    let done = write(&path, &text);
    if let Some(s) = store().as_mut() {
        if let Err(e) = &done {
            if !s.unwritten {
                host_sys::log::warn(&format!("people: {} not written (tried again at the next change): {e}", path.display()));
            }
            s.owed = true;
        }
        s.unwritten = done.is_err();
    }
}

fn write(path: &Path, text: &str) -> std::io::Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    crate::settings_now::write_whole(path, text)
}

/// Who plays, 1 to 4 (`api::people`: 1, the user there always was, while nobody was chosen). Any thread.
#[unsafe(no_mangle)]
pub extern "C" fn game_person() -> c_int {
    c_int::try_from(api::people::active()).unwrap_or(1)
}

/// The name of the one who plays into `out` (`cap` bytes, UTF-8, NUL-ended); 0 when they have none (and `""`). Any
/// thread.
///
/// # Safety
///
/// `out` writable for `cap` bytes.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn game_person_name(out: *mut c_char, cap: usize) -> c_int {
    let name = now().names.get(at(api::people::active())).cloned().unwrap_or_default();
    // SAFETY: the caller's contract.
    unsafe { crate::options::put_text(&name, out, cap) };
    c_int::from(!name.is_empty())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_file_is_read_back_as_it_was_written() {
        let mut p = People { last: 2, ..People::default() };
        p.names[0] = "Phillip".into();
        p.names[1] = "Ashley".into();
        p.names[3] = "Jo-Ann O'B.".into();
        assert_eq!(People::parse(&p.text()), p);
        assert_eq!(p.called(1), "Phillip");
        assert_eq!(p.called(3), "Player 3");
        assert_eq!(p.called(9), "Player 9", "no such person: no panic");
        assert_eq!(p.called(0), "Player 0");
    }

    #[test]
    fn a_file_that_is_not_one_is_a_first_start() {
        for text in ["", "not toml at all [", "last = 9", "last = -1", "last = \"x\"\nnames = 3"] {
            assert_eq!(People::parse(text), People::default(), "{text:?}");
        }
        let some = People::parse("last = 3\nnames = [\"Ashley\", 7, \"<b>x</b>\"]\nother = 1\n");
        assert_eq!((some.last, some.called(1).as_str(), some.called(2).as_str()), (3, "Ashley", "Player 2"));
        assert_eq!(some.names[2], "bxb");
    }

    /// What was changed last is in the file once `flush` returns, also when the writer's thread was at it already: the start
    /// menu's Quit closes the title right after.
    #[test]
    fn a_name_is_in_the_file_when_flush_returns() {
        let dir = std::env::temp_dir().join(format!("longshot-people-{}", std::process::id()));
        let path = dir.join("settings").join("people.toml");
        open(Some(path.clone()));
        for name in ["Phillip", "Ashley", "Jo-Ann", "Ashley"] {
            set_name(2, name);
            std::thread::scope(|s| {
                s.spawn(flush);
                flush();
                let people = People::parse(&std::fs::read_to_string(&path).unwrap_or_default());
                assert_eq!(people.called(2), name);
            });
        }
        *store() = None;
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_name_is_cleaned() {
        assert_eq!(clean("  Phillip  "), "Phillip");
        assert_eq!(clean("a  b"), "a b");
        assert_eq!(clean("Zoë"), "Zoë");
        assert_eq!(clean("a\"b=c\n"), "abc");
        assert_eq!(clean("Maximiliano Alexander"), "Maximiliano");
        assert_eq!(clean("abcdefghijklmnop").chars().count(), NAME_MAX);
        assert_eq!(clean("   "), "");
    }
}
