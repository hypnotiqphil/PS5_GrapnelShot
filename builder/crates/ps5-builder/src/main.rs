//! `grapnel-next-builder`: Grapnel Shot Next's PS5 title from a player's own copy of the game, on the player's PC.
//!
//! ```text
//! grapnel-next-builder cpu
//! grapnel-next-builder check --game <file.nup>
//! grapnel-next-builder build --game <file.nup> --out <folder> --work <folder> [--jobs N]
//! ```
//!
//! `cpu` says whether this PC's processor runs the shaders' preparation (x86-64-v3; the build itself runs on any). `check` says whether the
//! file is the game and the update this builds from. `build` is longshot-builder's own build of a game folder
//! with `RX_TARGET=ps5`: read, lift, compile, link, sign; `<out>` then holds `GRPN00002/` and `data/`. It prepares no shaders: the
//! console's are made after it by the package's preparation program (scripts/grapnel-next/package/next_build.py, which runs both and
//! sets the places in the environment: `LONGSHOT_ROOT`, `LONGSHOT_LLVM`, `LONGSHOT_HEADERS`, `LONGSHOT_PS5_KIT`, `LONGSHOT_PS5_RUST`).
//!
//! `--output json`: versioned JSON Lines events on stdout (build-core's report), as longshot-builder's. Exit status: 0 done, 1 stopped
//! (the `error` event says why), 2 a command line it does not take.

use build_core::Error;
use build_core::report::{Event, Format, Reporter};
use build_driver::{BuildOptions, GameSource, Places, Stages, build};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

const USAGE: &str = "usage: grapnel-next-builder cpu
       grapnel-next-builder check --game <file.nup> [--output json|text]
       grapnel-next-builder build --game <file.nup> --out <folder> --work <folder> [--jobs N] [--output json|text]";

/// The command line.
#[derive(Debug, Default, PartialEq)]
struct Args {
    command: String,
    game: PathBuf,
    out: PathBuf,
    work: PathBuf,
    jobs: Option<usize>,
    json: bool,
}

fn parse(args: &[String]) -> Result<Args, String> {
    let mut a = Args::default();
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        let mut value = || it.next().filter(|v| !v.is_empty()).ok_or_else(|| format!("{arg} needs a value"));
        match arg.as_str() {
            "cpu" | "check" | "build" if a.command.is_empty() => a.command = arg.clone(),
            "--game" => a.game = value()?.into(),
            "--out" => a.out = value()?.into(),
            "--work" => a.work = value()?.into(),
            "--jobs" => a.jobs = build_core::jobs::requested(Some(value()?)).map_err(|_| "--jobs: 1 or more, or 0 for automatic")?,
            "--output" => {
                a.json = match value()?.as_str() {
                    "json" => true,
                    "text" => false,
                    other => return Err(format!("--output: json or text, not {other:?}")),
                }
            }
            other => return Err(format!("unknown argument {other:?}")),
        }
    }
    let missing = match a.command.as_str() {
        "" => return Err("cpu, check or build".into()),
        "cpu" => return Ok(a),
        _ if a.game.as_os_str().is_empty() => "--game",
        "build" if a.out.as_os_str().is_empty() => "--out",
        "build" if a.work.as_os_str().is_empty() => "--work",
        _ => return Ok(a),
    };
    Err(format!("{} needs {missing}", a.command))
}

/// The instructions of x86-64-v3 this PC's processor lacks: the preparation's renderer is compiled for it, as every PC build of the game is.
fn lacks() -> Vec<&'static str> {
    #[cfg(target_arch = "x86_64")]
    {
        let has = [
            ("AVX", is_x86_feature_detected!("avx")),
            ("AVX2", is_x86_feature_detected!("avx2")),
            ("BMI1", is_x86_feature_detected!("bmi1")),
            ("BMI2", is_x86_feature_detected!("bmi2")),
            ("F16C", is_x86_feature_detected!("f16c")),
            ("FMA", is_x86_feature_detected!("fma")),
            ("LZCNT", is_x86_feature_detected!("lzcnt")),
            ("MOVBE", is_x86_feature_detected!("movbe")),
        ];
        has.iter().filter(|(_, has)| !has).map(|(name, _)| *name).collect()
    }
    #[cfg(not(target_arch = "x86_64"))]
    vec!["x86-64"]
}

/// The error event, with where the log is when the player can do nothing about it alone.
fn say(r: &Reporter, e: &Error, log: Option<&Path>) -> ExitCode {
    let text = match (e, log) {
        (Error::Player { .. }, _) | (_, None) => e.to_string(),
        (_, Some(log)) => format!("The build stopped on an error: {e}. The whole log: {}", log.display()),
    };
    r.send(Event::Error { code: e.code(), text });
    ExitCode::FAILURE
}

/// The build's options: no upscaler of a PC's, no shader preparation (this PC cannot run the title).
fn options(a: &Args, game: GameSource) -> BuildOptions {
    let mut o = BuildOptions::new(game, &a.out);
    (o.work, o.jobs, o.prepare_shaders) = (Some(a.work.clone()), a.jobs, false);
    o
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args_os().skip(1).map(|a| a.to_string_lossy().into_owned()).collect();
    let a = match parse(&args) {
        Ok(a) => a,
        Err(why) => {
            eprintln!("grapnel-next-builder: {why}\n{USAGE}");
            return ExitCode::from(2);
        }
    };
    if a.command == "cpu" {
        let lacks = lacks();
        println!("{}", if lacks.is_empty() { "x86-64-v3: yes".into() } else { format!("x86-64-v3: no ({})", lacks.join(", ")) });
        return if lacks.is_empty() { ExitCode::SUCCESS } else { ExitCode::FAILURE };
    }
    let mut r = Reporter::stdout(if a.json { Format::Json } else { Format::Text });
    let game = match GameSource::from_path(&a.game) {
        Ok(g) => g,
        Err(e) => return say(&r, &e, None),
    };
    if a.command == "check" {
        return match build::check(&game, &Stages::real(), &r) {
            Ok(true) => ExitCode::SUCCESS,
            Ok(false) => ExitCode::FAILURE,   // (another game or update: the `check` event says which)
            Err(e) => say(&r, &e, None),
        };
    }
    // (the one target of this program, whatever the environment says)
    if std::env::var("RX_TARGET").as_deref() != Ok("ps5") {
        eprintln!("grapnel-next-builder: RX_TARGET=ps5 is not set (scripts/grapnel-next/package/next_build.py starts this program)");
        return ExitCode::from(2);
    }
    let o = options(&a, game);
    let p = match Places::of(&o) {
        Ok(p) => p,
        Err(e) => return say(&r, &e, None),
    };
    let log = p.work.log();
    let tee = build_driver::log::Tee::new(Box::new(std::io::stdout()), &[&log], |error| eprintln!("{error}"));
    r.set_output(Box::new(tee));
    match build::build(&o, &p, &Stages::real(), &r) {
        Ok(_) => ExitCode::SUCCESS,
        Err(e) => say(&r, &e, Some(&log)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(line: &str) -> Result<Args, String> {
        parse(&line.split_whitespace().map(String::from).collect::<Vec<_>>())
    }

    #[test]
    fn the_command_line() {
        let a = args("build --game g.nup --out o --work w --jobs 3 --output json").unwrap();
        assert_eq!((a.command.as_str(), a.jobs, a.json), ("build", Some(3), true));
        assert_eq!((a.game, a.out, a.work), ("g.nup".into(), "o".into(), "w".into()));
        assert_eq!(args("build --game g --out o --work w --jobs 0").unwrap().jobs, None);
        assert_eq!(args("check --game g.nup").unwrap().game, PathBuf::from("g.nup"));
        assert_eq!(args("cpu").unwrap().command, "cpu");
        for bad in ["", "check", "build --game g", "build --game g --out o", "play --game g", "check --game", "check --game g --output xml"] {
            assert!(args(bad).is_err(), "{bad:?} was taken");
        }
    }

    #[test]
    fn a_build_prepares_no_shaders_here() {
        let a = args("build --game g.nup --out o --work w").unwrap();
        let o = options(&a, GameSource::Nup(a.game.clone()));
        assert!(!o.prepare_shaders && o.upscalers.is_empty() && !o.update);
        assert_eq!(o.work, Some(PathBuf::from("w")));
    }
}
