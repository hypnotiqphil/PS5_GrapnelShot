//! Who plays (the start menu's people, `longshot_game::start_menu`): up to four, each with saves of their own.
//!
//! The game knows one console user and keeps their saves in `save/<their id>/`. Each person here is such a user: the
//! first is the one there always was, so the saves made before there were people stay theirs, where they are; the others
//! have the ids after it. The host answers the game's account calls with the one who plays (`host/nn_applet.c`
//! `active_uid`, which asks `game_person`), so the game opens, writes and lists their saves alone.
//!
//! What looks for saves on the game's behalf (the title skip, `storage.saves.start`) looks in theirs alone too, once
//! somebody was chosen ([`folder_in_use`]). Before that, and on a PC with no start menu, nothing here changes anything.

use std::sync::atomic::{AtomicU32, Ordering};

/// How many people there can be.
pub const COUNT: u32 = 4;
/// The first person's user id, its low word first (`host/nn_applet.c` `user_uid`: the one user there was before).
pub const FIRST: [u64; 2] = [0x0000_0000_0000_0001, 0x5a3c_9e1f_0b7d_2468];

/// Who plays, 1 to [`COUNT`]; 0 while nobody was chosen.
static ACTIVE: AtomicU32 = AtomicU32::new(0);

/// `person` plays from now on (1 to [`COUNT`]; another number is the first). Before the game's first instruction: the
/// game asks for its user once, as it starts.
pub fn choose(person: u32) {
    ACTIVE.store(known(person), Ordering::Release);
}

/// Who plays, 1 to [`COUNT`]: the first while nobody was chosen.
#[must_use]
pub fn active() -> u32 {
    known(ACTIVE.load(Ordering::Acquire))
}

/// `person` when there is such a one, else the first.
#[must_use]
pub fn known(person: u32) -> u32 {
    if (1..=COUNT).contains(&person) { person } else { 1 }
}

/// `person`'s user id, its low word first, as the host hands it to the game.
#[must_use]
pub fn uid(person: u32) -> [u64; 2] {
    [FIRST[0] - 1 + u64::from(known(person)), FIRST[1]]
}

/// The name of `person`'s folder in `save/`: their id as the host writes it (`host/nn_fs.c`), its high word first.
#[must_use]
pub fn folder(person: u32) -> String {
    let [low, high] = uid(person);
    format!("{high:016x}{low:016x}")
}

/// The folder of the one who plays, `None` while nobody was chosen: every user's saves are looked through then, as
/// before there were people.
#[must_use]
pub fn folder_in_use() -> Option<String> {
    match ACTIVE.load(Ordering::Acquire) {
        0 => None,
        p => Some(folder(p)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_person_has_the_saves_there_were() {
        assert_eq!(folder(1), "5a3c9e1f0b7d24680000000000000001");
        assert_eq!(folder(2), "5a3c9e1f0b7d24680000000000000002");
        assert_eq!(folder(4), "5a3c9e1f0b7d24680000000000000004");
        assert_eq!(folder(0), folder(1), "no such person: the first");
        assert_eq!(folder(COUNT + 1), folder(1));
        let all: std::collections::BTreeSet<String> = (1..=COUNT).map(folder).collect();
        assert_eq!(all.len(), COUNT as usize, "each their own");
    }

    #[test]
    fn the_first_persons_id_is_the_hosts() {
        let host = include_str!("../../../../host/nn_applet.c");
        let line = host.lines().find(|l| l.contains("user_uid[2] = {")).expect("the host's user");
        let words: Vec<u64> = line
            .split("0x")
            .skip(1)
            .map(|w| u64::from_str_radix(w.split("ULL").next().unwrap(), 16).unwrap())
            .collect();
        assert_eq!(words, FIRST, "host/nn_applet.c's user_uid");
    }
}
