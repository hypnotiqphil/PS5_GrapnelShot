//! What the PS5 has of its own in the settings (Grapnel Shot Next): the rows a first start has, and the rows a start
//! leaves at their defaults whatever the file says.
//!
//! On a PC the file holds whatever the player chose, and a choice that leaves no picture is undone in the builder's
//! window or by editing the file. The console has neither, so no line of the file may keep the start menu from being
//! seen: the rows the renderer reads as it starts, a PC's graphics card, window, screen, memory and threads
//! ([`left_out`]), are not read there. They can be tried in the options menu for as long as the game runs, and the next
//! start is a good one again. Any other row can be undone in the start menu (its Reset settings).

use crate::engine_rules::{self, AutoChoice};

/// Whether this is the PS5's build.
pub const CONSOLE: bool = cfg!(target_vendor = "sie");

/// The Render resolution a first start has (its row's value: 75 %). It stays there: on a PC, Auto (this PC) starts at
/// 50 % and tries higher ones while the game runs, each try a hitch, by what it measures at the title and in the menus,
/// where the console is idle. The user's runs ended at this one.
pub const RESOLUTION: i64 = 2;

/// The mods whose rows a start leaves at their defaults on the console: a PC's memory, renderer, threads and
/// upscalers, and the host's. What the console needs of them is in its `hookshot_env.txt`, which goes over them.
const MODS_LEFT_OUT: [&str; 5] = [
    "system/memory-settings",
    "system/renderer-settings",
    "system/thread-settings",
    "system/upscaling-settings",
    "system/host-settings",
];

/// The rows, of the mods whose others are kept, that a start leaves at their defaults on the console.
const ROWS_LEFT_OUT: [&str; 24] = [
    "gpu_device",
    "fullscreen",
    "fullscreen_mode",
    "vsync",
    "nvidia_reflex",
    "amd_anti-lag_2",
    "headset",
    "ultrawide",
    "output_res",
    "handheld_profile",
    "reshade_preset",
    "ray_tracing_preset",
    "fsr4_model",
    "astc_as_rgba8",
    "descriptor_reuse",
    "sampler_cache",
    "threaded_rendering",
    "present_queue",
    "game_queue_priority",
    "robust_buffers",
    "compact_pct",
    "capture_min_mb",
    "astc_bc_all",
    "mirror_heat",
];
/// And those whose names begin so: the upscalers', frame generation's, ray tracing's and HDR's, and the lines that hold
/// a PC's devices.
const KINDS_LEFT_OUT: [&str; 8] = [
    "dlss",
    "frame_generation",
    "rt_",
    "intel_",
    "hdr",
    "gpu_device_",
    "fullscreen_monitor",
    "dead_target_",
];

/// The lines a start on the console has when its file has none: what Auto (this PC) chose there (its lowest tier's rows,
/// which every run of it had), at [`RESOLUTION`], as rows the player chose (the Quality preset Custom), so that nothing
/// moves them.
#[must_use]
pub fn first_rows() -> Vec<(&'static str, i64)> {
    let tier = AutoChoice { tier: 1, upscaler: 0, resolution: 0 };
    let mut rows = engine_rules::preset_lines(engine_rules::AUTO_PRESET, 0, |_| false, tier);
    for (k, v) in &mut rows {
        if *k == "resolution" {
            *v = RESOLUTION;
        }
    }
    rows.push(("quality_preset", 0));
    rows
}

/// Whether a start on the console leaves `line` at its default: `owner` the mod whose setting it is.
#[must_use]
pub fn left_out(line: &str, owner: Option<&str>) -> bool {
    owner.is_some_and(|m| MODS_LEFT_OUT.contains(&m))
        || ROWS_LEFT_OUT.contains(&line)
        || KINDS_LEFT_OUT.iter().any(|k| line.starts_with(k))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_first_start_has_what_the_console_ran_with() {
        let rows = first_rows();
        let of = |k: &str| rows.iter().find(|r| r.0 == k).map(|r| r.1);
        for (k, v) in [
            ("dlss", 0),
            ("upscaling", 0),
            ("sharpness", 0),
            ("frame_pacing", 1),
            ("game_speed", 1),
            ("handheld_profile", 0),
            ("memory_budget", 1),
            ("resolution", RESOLUTION),
            ("quality_preset", 0),
        ] {
            assert_eq!(of(k), Some(v), "{k}");
        }
        assert_eq!(rows.len(), 9, "and nothing else: {rows:?}");
    }

    #[test]
    fn the_mods_left_out_are_mods_and_keep_the_players_rows() {
        let ids: Vec<String> =
            crate::registry::NATIVE_MODS.iter().map(|m| m.manifest().id.to_string()).collect();
        for m in MODS_LEFT_OUT {
            assert!(ids.iter().any(|i| i == m), "{m} is a built-in mod");
        }
        // (every row of the start menu is read at the start)
        for r in crate::start_menu::logic::rows() {
            assert!(!left_out(r.key, Some(&format!("system/{}", r.of))), "{}", r.key);
        }
    }

    /// The rows are named as the built-in mods' settings are: one renamed there would be read again on the console, and
    /// this says so.
    #[test]
    fn the_rows_left_out_are_rows() {
        let schema = crate::settings_file::Schema::native();
        let lines: Vec<String> = schema.settings().map(|(_, line, _)| line.to_owned()).collect();
        for r in ROWS_LEFT_OUT {
            assert!(lines.iter().any(|l| l == r), "{r} is a line of the settings file");
        }
        // (a device's lines are its mod's too, though no setting has their name)
        for k in KINDS_LEFT_OUT {
            let devices = ["gpu_device_id", "fullscreen_monitor_id"].iter().any(|l| l.starts_with(k) && schema.owner(l).is_some());
            assert!(devices || lines.iter().any(|l| l.starts_with(k)), "{k}... are lines of the settings file: {lines:?}");
        }
    }
}
