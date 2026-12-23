//! (Grapnel Shot Next) The game for the PS5: `RX_TARGET=ps5` with `LONGSHOT_PS5_KIT=<folder>`, the PS5 kit (Grapnel's
//! toolchain zip, `grapnel-toolchain-*-windows-x64.zip`, unpacked: the payload SDK, `ps5_recipe.json`, the console's RADV,
//! PS5_Vulkan's tools and runtime, clang's builtins, dav1d, the Vulkan headers) plus `rust/liblongshot_rs.a`, the game's
//! Rust built for `x86_64-sie-ps5` (rust std's FreeBSD port, build-std).
//!
//! Everything is compiled as for Linux (the host's POSIX layer, `host/posix`), with the console's target flags in place of
//! the system's, and the console's own files of `host/posix` (`ps5_*.c`). The renderer is not a module there (a title
//! loads no module of its own): its objects go into the one executable with the game's. The link is
//! [`link_title`]: Grapnel's (`nx2/toolchain_ps5.py link_title`, PS5_VulkanTemplate's `link-title.sh`) — the CRT, the
//! AGC link stubs, the recipe's lld command with RADV, then PS5_Vulkan's `ps5-native-tool` making the console's
//! executable and its signed `eboot.bin`, and the title folder `GRPN00002` (`sce_sys/param.json` and its art, `sce_module/libc.prx`,
//! the storage broker).
//!
//! The title is Grapnel Shot Next, apart from Grapnel Shot (GRPN00001): its own title id, its own data folder
//! (`/data/grapnel-next`, host/posix/ps5_data_folder.h) and its own saves.

use build_core::{Error, IoContext, Result};
use serde_json::Value;
use std::path::{Path, PathBuf};
use std::process::Command;

/// The title's id (Grapnel Shot's is GRPN00001).
pub const TITLE_ID: &str = "GRPN00002";
/// The title's name, as the console's home screen shows it.
pub const TITLE_NAME: &str = "Grapnel Shot Next";
/// contentId's 16 characters after the title id.
pub const CONTENT_LABEL: &str = "GRAPNELNEXT00000";

/// The title's flexible memory in MiB (param.json's kernel.flexibleMemorySize): Grapnel's 1024, the most the console
/// takes, which every segment of the eboot is charged to at load. `HOOKSHOT_PS5_FLEXIBLE_MB` another (2 to 1024).
pub const FLEXIBLE_MB: u64 = 1024;

/// Between the image's .bss and the write-watch table (a64_dirty): the native tool's dynamic-data segment goes there.
const DIRTY_GAP: u64 = 64 << 20;

/// host/'s C files the console leaves out: the renderer's profile writer, the Windows window, movies and wgpu stand-in,
/// SDL's desktop layer (host/posix/hos_sdl_ps5.c is the console's), the PC's crash record, report and dialog (stand-ins in
/// host/posix/ps5_stubs.c), dav1d's PC movies (host/posix/ps5_dav1d.c is the console's).
pub const HOST_LEFT_OUT: [&str; 9] = [
    "pgo_rt.c",
    "display.c",
    "mf_av1.c",
    "rx_nowgpu.c",
    "hos_sdl.c",
    "dav1d_av1.c",
    "hos_crash_record.c",
    "hos_crash_dialog.c",
    "hos_report_run.c",
];

/// host/posix's files the console compiles: the Win32 calls on POSIX and SDL's display as on Linux, and the console's own.
pub const POSIX_SOURCES: [&str; 22] = [
    "win32_posix.c",
    "display_sdl.c",
    "linux_stubs.c",
    "ps5_platform.c",
    "ps5_window.c",
    "ps5_fiber.c",
    "ps5_files.c",
    "ps5_stdio.c",
    "ps5_broker_client.c",
    "hos_sdl_ps5.c",
    "ps5_stubs.c",
    "ps5_early.c",
    "ps5_dav1d.c",
    "ps5_pthread_count.c",
    "ps5_heap_pieces.c",
    "ps5_compile_heap.c",
    "ps5_shader_cache.c",
    "ps5_shader_index.c",
    "ps5_relaunch.c",
    "ps5_rust_libc.c",
    "ps5_tls.c",
    "ps5_gpu_submit.c",
];

/// host/posix/ps5_gpu_submit.c's wraps: the driver's submits and suspend points, made by a thread of their own.
const GPU_SUBMIT_WRAPS: [&str; 2] = ["sceAgcDriverSubmitDcb", "sceAgcSuspendPoint"];

/// host/posix/ps5_compile_heap.c's wraps: the heap's allocations and its segments' return, the driver's compiles.
const COMPILE_HEAP_WRAPS: [&str; 9] = [
    "ps5_heap_malloc",
    "ps5_heap_calloc",
    "ps5_heap_memalign",
    "ps5p_heap_unmap",
    "radv_CreateGraphicsPipelines",
    "radv_CreateComputePipelines",
    "radv_shader_create",
    "radv_pipeline_cache_insert",
    "vk_pipeline_cache_lookup_object",
];

/// host/posix/ps5_shader_cache.c's wraps: the driver's shader cache, its and a part's reads and writes, and a part's list
/// (ps5_shader_index.c).
const SHADER_CACHE_WRAPS: [&str; 11] = [
    "mesa_cache_db_open_exclusive",
    "mesa_cache_db_close",
    "mesa_cache_db_set_size_limit",
    "mesa_cache_db_has_space",
    "mesa_cache_db_entry_remove",
    "mesa_cache_db_eviction_score",
    "mesa_cache_db_read_entry",
    "mesa_cache_db_entry_write",
    "mesa_cache_db_multipart_read_entry",
    "mesa_cache_db_multipart_entry_write",
    "mesa_cache_db_multipart_close",
];

/// Names the linker defines itself (left out of the weak references set to 0).
const LINKER_DEFINED: [&str; 16] = [
    "__preinit_array_",
    "__init_array_",
    "__fini_array_",
    "__start_",
    "__stop_",
    "__ehdr_start",
    "__executable_start",
    "_DYNAMIC",
    "_GLOBAL_OFFSET_TABLE_",
    "__dso_handle",
    "__bss_start",
    "_end",
    "_etext",
    "_edata",
    "__eh_frame",
    "__tls_",
];

/// The PS5 kit.
#[derive(Debug)]
pub struct Kit {
    /// The kit's folder.
    pub root: PathBuf,
    /// The payload SDK (`sdk/`).
    pub sdk: PathBuf,
    /// PS5_Vulkan (`ps5_vulkan/`): its native tool, CRT, runtime and stubs.
    pub vk: PathBuf,
    /// The recipe (`ps5_recipe.json`), its places filled in.
    recipe: Value,
    /// The game's Rust for the console (`rust/liblongshot_rs.a`, or `LONGSHOT_PS5_RUST`).
    pub rust: PathBuf,
    /// dav1d for the console: its include folders and archive, when the kit has it.
    pub dav1d: Option<([PathBuf; 2], PathBuf)>,
    /// FFmpeg cross-built for the console (scripts/grapnel-next/build-ffmpeg-ps5.sh): its include folder and the
    /// static libraries host/nn_video.c needs, when they are there. With it the movies go through a real libavcodec
    /// and libswscale, as Oberon's PS5 port does, in place of host/posix/ps5_dav1d.c's stand-ins.
    pub ffmpeg: Option<(PathBuf, Vec<PathBuf>)>,
}

fn strs(v: &Value) -> Vec<String> {
    v.as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default()
}

fn fill(v: &Value, places: &[(&str, String)]) -> Value {
    match v {
        Value::String(s) => {
            let mut t = s.clone();
            for (k, p) in places {
                t = t.replace(&format!("{{{k}}}"), p);
            }
            Value::String(t)
        }
        Value::Array(a) => Value::Array(a.iter().map(|x| fill(x, places)).collect()),
        Value::Object(o) => Value::Object(o.iter().map(|(k, x)| (k.clone(), fill(x, places))).collect()),
        other => other.clone(),
    }
}

/// A path as a command's argument, with forward slashes (lld, clang and the native tool take them on Windows too).
/// FFmpeg cross-built for the console: `HOOKSHOT_PS5_FFMPEG`, else `<kit>/../ps5-deps/ffmpeg` (where
/// scripts/grapnel-next/build-ffmpeg-ps5.sh puts it), else `<kit>/ffmpeg`. swresample is not among them: nothing in
/// host/ asks for it, and the console's build leaves it out.
fn find_ffmpeg(dir: &Path) -> Option<(PathBuf, Vec<PathBuf>)> {
    let mut tried: Vec<PathBuf> = Vec::new();
    if let Some(p) = std::env::var_os("HOOKSHOT_PS5_FFMPEG") {
        tried.push(PathBuf::from(p));
    }
    if let Some(up) = dir.parent() {
        tried.push(up.join("ps5-deps").join("ffmpeg"));
    }
    tried.push(dir.join("ffmpeg"));
    for pre in tried {
        let inc = pre.join("include");
        let libs: Vec<PathBuf> =
            ["avcodec", "swscale", "avutil"].iter().map(|l| pre.join("lib").join(format!("lib{l}.a"))).collect();
        if inc.join("libavcodec").join("avcodec.h").is_file() && libs.iter().all(|l| l.is_file()) {
            return Some((inc, libs));
        }
    }
    None
}

fn arg(p: &Path) -> String {
    p.display().to_string().replace('\\', "/")
}

impl Kit {
    /// The kit in `dir`: its recipe read, the files the build needs there.
    pub fn open(dir: &Path) -> Result<Kit> {
        if dir.as_os_str().is_empty() {
            return Err(Error::player(
                "ps5_kit_missing",
                "RX_TARGET=ps5: LONGSHOT_PS5_KIT is not set (the PS5 kit's folder: Grapnel's toolchain, unpacked)",
            ));
        }
        let path = dir.join("ps5_recipe.json");
        let text = std::fs::read_to_string(&path).at(&path)?;
        let raw: Value = serde_json::from_str(&text).map_err(|e| Error::format(path.display().to_string(), e.to_string()))?;
        if raw.get("format").and_then(Value::as_u64) != Some(1) {
            return Err(Error::format(path.display().to_string(), "not a recipe this builder reads (format 1)"));
        }
        let rel = |k: &str| raw.get(k).and_then(Value::as_str).map(|r| dir.join(r)).unwrap_or_default();
        let places = [
            ("toolchain", arg(dir)),
            ("sdk", arg(&dir.join("sdk"))),
            ("vk", arg(&dir.join("ps5_vulkan"))),
            ("radv", arg(&rel("radv"))),
            ("builtins", arg(&rel("builtins"))),
        ];
        let recipe = fill(&raw, &places);
        let rust =
            std::env::var_os("LONGSHOT_PS5_RUST").map(PathBuf::from).unwrap_or_else(|| dir.join("rust/liblongshot_rs.a"));
        let d = dir.join("dav1d");
        let dav1d = d
            .join("src/libdav1d.a")
            .is_file()
            .then(|| ([d.join("include"), d.join("include-src")], d.join("src/libdav1d.a")));
        let ffmpeg = find_ffmpeg(dir);
        let kit =
            Kit { root: dir.to_path_buf(), sdk: dir.join("sdk"), vk: dir.join("ps5_vulkan"), recipe, rust, dav1d, ffmpeg };
        let need = [
            kit.sdk.join("target/lib/libc.a"),
            rel("radv"),
            rel("builtins"),
            kit.vk.join("tooling/native/app_crt.cpp"),
            kit.vk.join("runtime/libc.prx"),
        ];
        let missing: Vec<String> = need.iter().filter(|p| !p.exists()).map(|p| p.display().to_string()).collect();
        if !missing.is_empty() {
            return Err(Error::player("ps5_kit_incomplete", format!("the PS5 kit lacks {}", missing.join(", "))));
        }
        Ok(kit)
    }

    fn section(&self, path: &[&str]) -> &Value {
        path.iter().fold(&self.recipe, |v, k| v.get(*k).unwrap_or(&Value::Null))
    }

    /// The target's flags for every compile, C and C++ alike: the recipe's, less its libraries and its C-only `-isystem`
    /// (the SDK's C headers come with `-isysroot`; an `-isystem` before libc++'s would put them first), with libc++'s
    /// headers and C++'s RTTI and exceptions, which C leaves (no unused-argument warning: the recipe's own brackets).
    pub fn target_flags(&self) -> Vec<String> {
        let mut out = Vec::new();
        let before = strs(self.section(&["compile", "c", "before"]));
        let mut it = before.iter().peekable();
        while let Some(a) = it.next() {
            match a.as_str() {
                "-L" | "-isystem" => {
                    it.next();
                }
                "--end-no-unused-arguments" => {}
                x if x.starts_with("-l") => {}
                x => out.push(x.to_string()),
            }
        }
        if out.first().map(String::as_str) != Some("--start-no-unused-arguments") {
            out.insert(0, "--start-no-unused-arguments".into());
        }
        out.extend(["-stdlib++-isystem".into(), arg(&self.sdk.join("target/include/c++/v1"))]);
        out.extend(["-frtti".into(), "-fexceptions".into(), "--end-no-unused-arguments".into()]);
        out
    }

    /// The console's CPU (Zen 2): x86-64-v3, tuned for it; no contraction, as every game build.
    pub fn cpu() -> Vec<String> {
        ["-march=x86-64-v3", "-mtune=znver2", "-ffp-contract=off"].map(String::from).to_vec()
    }

    /// The Vulkan, SPIR-V and VMA headers (the kit's CPM cache): their package roots.
    pub fn headers(&self) -> [Option<PathBuf>; 3] {
        let first = |name: &str| {
            let d = self.root.join("cpm").join(name);
            let mut v: Vec<PathBuf> =
                std::fs::read_dir(&d).ok()?.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
            v.sort();
            v.into_iter().next()
        };
        [first("vulkanheaders"), first("spirv-headers"), first("vulkanmemoryallocator")]
    }

    /// The host's own flags on the console: FFmpeg's stand-in headers before host/posix (no FFmpeg there: the movies
    /// are dav1d's), the call checks Grapnel builds with, dav1d's headers when the kit has it.
    pub fn host_flags(&self, posix: &Path) -> Vec<String> {
        let mut f: Vec<String> =
            vec!["-Werror=implicit-function-declaration".into(), "-Werror=int-conversion".into()];
        match &self.ffmpeg {
            // (a real FFmpeg for the console: its own headers, and ps5_stubs.c's stand-ins left out by the define)
            Some((inc, _)) => {
                f.push(format!("-I{}", arg(inc)));
                f.push("-DHOOKSHOT_PS5_FFMPEG".into());
            }
            None => {
                f.push(format!("-I{}", arg(&posix.join("ps5_noffmpeg"))));
                if let Some((inc, _)) = &self.dav1d {
                    f.extend(inc.iter().map(|d| format!("-I{}", arg(d))));
                    f.push("-DHOOKSHOT_PS5_DAV1D".into());
                }
            }
        }
        f
    }

    fn native_tool(&self) -> PathBuf {
        let exe = if cfg!(windows) { ".exe" } else { "" };
        self.vk.join(format!("build/host/ps5-native-tool{exe}"))
    }
}

/// What the title's link takes.
pub struct TitleInputs<'a> {
    /// The folder the build writes to: `ps5-link/` (the link's work) and the title folder `GRPN00002/` go there.
    pub out: &'a Path,
    /// The tree (`ps5/stubs/`, `host/posix/ps5_broker_payload.c`).
    pub root: &'a Path,
    /// Linked whole: the lifted game, the lift's C and the renderer (reached through tables and weak references only).
    pub whole: Vec<PathBuf>,
    /// Linked as an archive, its members as they are needed: the host's C and the third-party code.
    pub archived: Vec<PathBuf>,
    /// The game's Rust library and what it needs.
    pub rust: Vec<String>,
    /// clang (the builder's LLVM, as lld and llvm-ar below).
    pub cc: &'a Path,
    /// ld.lld.
    pub lld: PathBuf,
    /// llvm-ar.
    pub ar: PathBuf,
    /// lld's threads.
    pub jobs: usize,
}

fn run(cmd: &[String], log: &mut String) -> std::result::Result<(), String> {
    log.push_str(&format!("$ {}\n", cmd.join(" ")));
    let out = Command::new(&cmd[0]).args(&cmd[1..]).output().map_err(|e| format!("{}: {e}", cmd[0]))?;
    log.push_str(&String::from_utf8_lossy(&out.stdout));
    log.push_str(&String::from_utf8_lossy(&out.stderr));
    if out.status.success() {
        Ok(())
    } else {
        let said = String::from_utf8_lossy(&out.stderr);
        let tail: Vec<&str> = said.lines().rev().take(40).collect::<Vec<_>>().into_iter().rev().collect();
        Err(format!("{} failed ({}):\n{}", cmd[0], out.status, tail.join("\n")))
    }
}

/// `n` bytes of `d` at `at`, little-endian (0 past its end: a damaged file has no symbols, and the link then says so).
fn le(d: &[u8], at: usize, n: usize) -> u64 {
    d.get(at..at + n).map_or(0, |b| b.iter().rev().fold(0, |v, x| v << 8 | u64::from(*x)))
}

/// (name, kind) of the symbols of one 64-bit ELF file: `w` a weak reference, `U` another reference, `T` a definition, local ones among
/// them; the sections' and files' own entries left out. `dynamic`: a shared object's dynamic symbols.
fn elf_symbols(d: &[u8], dynamic: bool, out: &mut Vec<(String, char)>) {
    if !d.starts_with(b"\x7fELF\x02\x01") {
        return;
    }
    let (headers, size) = (le(d, 0x28, 8) as usize, le(d, 0x3a, 2) as usize);
    let section = |i: usize, at: usize, n: usize| le(d, headers + i * size + at, n) as usize;
    // (more than 65,279 sections, a file of the game's code cut one function a section: their number is in the first one's size)
    let count = match le(d, 0x3c, 2) as usize {
        0 if headers != 0 => section(0, 32, 8),
        n => n,
    };
    let kind = if dynamic { 11 } else { 2 };
    for i in (0..count).filter(|i| section(*i, 4, 4) == kind) {
        let (at, bytes) = (section(i, 24, 8), section(i, 32, 8));
        let names = section(section(i, 40, 4), 24, 8);
        for s in (at + 24..at + bytes).step_by(24) {
            let (name, info, index) = (names + le(d, s, 4) as usize, le(d, s + 4, 1), le(d, s + 6, 2));
            let end = d.get(name..).and_then(|n| n.iter().position(|b| *b == 0)).unwrap_or(0);
            if end == 0 || matches!(info & 15, 3 | 4) {
                continue;
            }
            let k = match (index, info >> 4) {
                (0, 2) => 'w',
                (0, _) => 'U',
                _ => 'T',
            };
            out.push((String::from_utf8_lossy(&d[name..name + end]).into_owned(), k));
        }
    }
}

/// The symbols of a file of the link, an ELF object, an archive's members or (`dynamic`) a shared object: what `llvm-nm -P` lists of it,
/// read here, as the compiler a player's package carries has no nm.
fn symbols(path: &Path, dynamic: bool) -> std::result::Result<Vec<(String, char)>, String> {
    let d = std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let mut out = Vec::new();
    if d.starts_with(b"!<arch>\n") {
        let mut at = 8;
        while at + 60 <= d.len() {
            let size = std::str::from_utf8(&d[at + 48..at + 58]).ok().and_then(|s| s.trim().parse::<usize>().ok());
            let Some(member) = size.and_then(|n| d.get(at + 60..at + 60 + n)) else {
                return Err(format!("{}: a member that ends past the archive", path.display()));
            };
            elf_symbols(member, false, &mut out);
            at += 60 + member.len() + member.len() % 2;
        }
    } else if d.starts_with(b"\x7fELF") {
        elf_symbols(&d, dynamic, &mut out);
    } else {
        return Err(format!("{} is neither an ELF file nor an archive", path.display()));
    }
    Ok(out)
}

/// The weak references of `ours` that nothing linked defines: a PIE's link makes each an import, and the native tool
/// refuses an import no module exports; 0 here as on a PC (`--defsym`): the thread_local init functions of
/// constant-initialised thread_locals, the host's optional entry points.
fn weak_undefined(ours: &[PathBuf], others: &[PathBuf]) -> std::result::Result<Vec<String>, String> {
    use std::collections::BTreeSet;
    let (mut weak, mut defined) = (BTreeSet::new(), BTreeSet::new());
    for p in ours {
        for (n, k) in symbols(p, false)? {
            match k {
                'w' => weak.insert(n),
                'U' => false,
                _ => defined.insert(n),
            };
        }
    }
    let mut want: BTreeSet<String> =
        weak.difference(&defined).filter(|n| !LINKER_DEFINED.iter().any(|p| n.starts_with(p))).cloned().collect();
    for p in others {
        if want.is_empty() {
            break;
        }
        for (n, k) in symbols(p, p.extension().is_some_and(|e| e == "so"))? {
            if k == 'T' {
                want.remove(&n);
            }
        }
    }
    Ok(want.into_iter().collect())
}

/// sce_sys/param.json (Grapnel's, this title's id and name; LF line ends).
pub fn param_json(flexible_mb: u64) -> String {
    let mut v = serde_json::json!({
        "ageLevel": {"default": 0}, "applicationCategoryType": 0, "applicationDrmType": "free", "attribute": 0,
        "attribute2": 0, "attribute3": 0x80040, "conceptId": &TITLE_ID[4..], "contentBadgeType": 1,
        "contentId": format!("UP9000-{TITLE_ID}_00-{CONTENT_LABEL}"), "contentVersion": "01.000.000",
        "downloadDataSize": 256,
        "gameIntent": {"permittedIntents": [{"intentType": "launchActivity"}]},
        "localizedParameters": {"defaultLanguage": "en-US", "en-US": {"titleName": TITLE_NAME}}, "masterVersion": "01.00",
        "pubtools": {"creationDate": "2026-12-11 00:00:00", "loudnessSnd0": "-28.00", "toolVersion": "2.00"},
        "requiredSystemSoftwareVersion": "0x0000000000000000", "sdkVersion": "0x0000000000000000", "titleId": TITLE_ID,
        "versionFileUri": ""
    });
    if flexible_mb != 448 {
        v["kernel"] = serde_json::json!({"flexibleMemorySize": flexible_mb << 20});
    }
    // (serde_json's map keeps its keys sorted: the same file on every PC)
    serde_json::to_string_pretty(&v).unwrap_or_default() + "\n"
}

/// The link's script: the recipe's layout (its `-T`, INCLUDEd) with the write-watch table (`a64_dirty`, the lift's
/// runtime, its own section with -fdata-sections) out of .bss, which the console charges to the title's flexible memory
/// at load: placed past .bss, 2 MiB aligned, backed with direct memory at start by host/posix/ps5_early.c.
/// HOOKSHOT_PS5_DIRTY_IN_BSS=1: the recipe's script as it is.
fn dirty_script(work: &Path, script: Vec<String>) -> Result<Vec<String>> {
    let Some(i) = script.iter().position(|a| a == "-T") else { return Ok(script) };
    if std::env::var("HOOKSHOT_PS5_DIRTY_IN_BSS").as_deref() == Ok("1") || i + 1 >= script.len() {
        return Ok(script);
    }
    let ld = work.join("grapnel-next-ps5.ld");
    let text = format!(
        "/* build-compile ps5.rs: the recipe's layout, the lift's write-watch table out of the image's .bss (backed with\n   \
         direct memory at start by host/posix/ps5_early.c) */\nSECTIONS {{ /DISCARD/ : {{ *(.bss.a64_dirty) }} }}\n\
         INCLUDE \"{}\"\na64_dirty = ALIGN(ADDR(.bss) + SIZEOF(.bss) + {DIRTY_GAP:#x}, 0x200000);\n",
        script[i + 1]
    );
    std::fs::write(&ld, text).at(&ld)?;
    let mut out = script;
    out[i + 1] = arg(&ld);
    Ok(out)
}

/// The eboot and the title folder: `Ok(Ok(title folder))`, `Ok(Err(what failed))` for a link that failed (its log in
/// `ps5-link/link.log`).
pub fn link_title(kit: &Kit, t: &TitleInputs, log: &dyn Fn(&str)) -> Result<std::result::Result<PathBuf, String>> {
    let work = t.out.join("ps5-link");
    let (obj, stubs_dir) = (work.join("obj"), work.join("stubs"));
    for d in [&obj, &stubs_dir] {
        std::fs::create_dir_all(d).at(d)?;
    }
    let mut text = String::new();
    let res = link_steps(kit, t, &work, &mut text, log);
    let log_path = work.join("link.log");
    std::fs::write(&log_path, &text).at(&log_path)?;
    Ok(res.map_err(|e| format!("{e} (the link's log: {})", log_path.display())))
}

fn link_steps(
    kit: &Kit,
    t: &TitleInputs,
    work: &Path,
    log: &mut String,
    say: &dyn Fn(&str),
) -> std::result::Result<PathBuf, String> {
    let io = |p: &Path, e: std::io::Error| format!("{}: {e}", p.display());
    let cc = arg(t.cc);
    let crt_flags = strs(kit.section(&["crt", "before"]));
    let obj = work.join("obj");
    // 1. the CRT, and the link stubs no SDK stub has (AGC's, and lot 86's microphone)
    let crt = obj.join("app_crt.o");
    let mut c = vec![cc.clone()];
    c.extend(crt_flags.iter().cloned());
    c.extend(["-std=c++20", "-O2", "-fno-exceptions", "-fno-rtti", "-c"].map(String::from));
    c.extend([arg(&kit.vk.join("tooling/native/app_crt.cpp")), "-o".into(), arg(&crt)]);
    run(&c, log)?;
    let lld_case = |case: &str, args: Vec<String>| -> Vec<String> {
        let mut v = vec![arg(&t.lld)];
        v.extend(strs(kit.section(&["lld", case, "before"])));
        v.extend(args);
        v.extend(strs(kit.section(&["lld", case, "after"])));
        v
    };
    let mut stubs = Vec::new();
    for (library, src) in [
        ("libSceAgc", kit.vk.join("vendor/ps5/sdk/stubs/agc_canary_link_stub.c")),
        ("libSceAgcDriver", kit.vk.join("vendor/ps5/sdk/stubs/agc_driver_canary_link_stub.c")),
        ("libSceAudioIn", t.root.join("ps5/stubs/libSceAudioIn_link_stub.c")),
    ] {
        let o = obj.join(format!("{library}_stub.o"));
        let so = work.join("stubs").join(format!("{library}.so"));
        let mut c = vec![cc.clone()];
        c.extend(crt_flags.iter().cloned());
        c.extend(["-std=c11", "-O2", "-fPIC", "-c"].map(String::from));
        c.extend([arg(&src), "-o".into(), arg(&o)]);
        run(&c, log)?;
        let args = ["--shared", "-soname", &format!("{library}.prx"), "-o", &arg(&so), &arg(&o)].map(String::from).to_vec();
        run(&lld_case("nopie+script", args), log)?;
        stubs.push(so);
    }
    // 2. the archive of what is linked as needed
    let host_a = work.join("libgrapnel_next_host.a");
    let _ = std::fs::remove_file(&host_a);
    let rsp = work.join("archived.rsp");
    let list: String = t.archived.iter().map(|p| format!("\"{}\"\n", arg(p))).collect();
    std::fs::write(&rsp, list).map_err(|e| io(&rsp, e))?;
    run(&[arg(&t.ar), "rcs".into(), arg(&host_a), format!("@{}", arg(&rsp))], log)?;
    // 3. the recipe's link: its script (the table out of .bss), flags and inputs (RADV whole, libc++, the platform)
    let map = work.join("radv-platform-local.map");
    let map_text = kit.section(&["link", "map"]).as_str().unwrap_or_default().to_string();
    std::fs::write(&map, map_text).map_err(|e| io(&map, e))?;
    let with_map = |v: Vec<String>| -> Vec<String> { v.into_iter().map(|a| a.replace("{map}", &arg(&map))).collect() };
    let script = dirty_script(work, with_map(strs(kit.section(&["link", "script"])))).map_err(|e| e.to_string())?;
    let flags = with_map(strs(kit.section(&["link", "flags"])));
    let inputs = with_map(strs(kit.section(&["link", "inputs"])));
    let lib = kit.sdk.join("target/lib");
    let mut sos: Vec<PathBuf> = std::fs::read_dir(&lib)
        .map_err(|e| io(&lib, e))?
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|x| x == "so"))
        .collect();
    sos.sort();
    let mut others: Vec<PathBuf> =
        inputs.iter().filter(|x| x.ends_with(".a")).map(PathBuf::from).filter(|p| p.is_file()).collect();
    others.extend(stubs.iter().cloned());
    others.extend(sos.iter().cloned());
    let mut ours = t.whole.clone();
    ours.push(host_a.clone());
    let defsyms = weak_undefined(&ours, &others)?;
    log.push_str(&format!("weak references set to 0: {}\n", defsyms.join(" ")));
    let elf = work.join("llvm-pie.elf");
    let whole_rsp = work.join("whole.rsp");
    let list: String = t.whole.iter().map(|p| format!("\"{}\"\n", arg(p))).collect();
    std::fs::write(&whole_rsp, list).map_err(|e| io(&whole_rsp, e))?;
    let mut args = vec![format!("--threads={}", t.jobs.max(1))];
    args.extend(script);
    args.push("--eh-frame-hdr".into());
    args.extend(flags);
    for w in ["fopen", "fwrite", "ps5p_heap_map", "sceKernelAllocateDirectMemory", "sceKernelReleaseDirectMemory"] {
        args.push(format!("--wrap={w}"));
    }
    for w in ["sceKernelMapDirectMemory", "create_mspace"] {
        args.push(format!("--wrap={w}"));
    }
    args.extend(COMPILE_HEAP_WRAPS.iter().map(|w| format!("--wrap={w}")));
    args.extend(SHADER_CACHE_WRAPS.iter().map(|w| format!("--wrap={w}")));
    args.extend(GPU_SUBMIT_WRAPS.iter().map(|w| format!("--wrap={w}")));
    for n in ["mutex_init", "mutex_destroy", "cond_init", "cond_destroy", "rwlock_init", "rwlock_destroy"] {
        args.push(format!("--wrap=pthread_{n}"));
    }
    args.extend(defsyms.iter().map(|n| format!("--defsym={n}=0")));
    args.extend(["-u", "mkwvk_init", "-u", "vk_icdGetInstanceProcAddr", "--version-script"].map(String::from));
    args.push(arg(&kit.vk.join("tooling/native/app-symbols.map")));
    args.extend(["--exclude-libs=ALL", "-e", "_start", "-o"].map(String::from));
    args.extend([arg(&elf), format!("-Map={}", arg(&elf.with_extension("map"))), arg(&crt)]);
    args.extend(["--whole-archive".into(), format!("@{}", arg(&whole_rsp)), "--no-whole-archive".into()]);
    args.push(arg(&host_a));
    args.extend(t.rust.iter().cloned());
    if let Some((_, libs)) = &kit.ffmpeg {
        // (before dav1d's archive: libavcodec's libdav1d decoder asks for its symbols)
        args.extend(libs.iter().map(|p| arg(p)));
    }
    if let Some((_, a)) = &kit.dav1d {
        args.push(arg(a));
    }
    args.extend(stubs.iter().map(|p| arg(p)));
    args.extend(inputs);
    args.push("--as-needed".into());
    args.extend(sos.iter().map(|p| arg(p)));
    let cmd = lld_case("pie", args);
    let _ = std::fs::write(work.join("link-command.txt"), cmd.join(" ") + "\n");
    let t0 = std::time::Instant::now();
    run(&cmd, log)?;
    let mb = std::fs::metadata(&elf).map_or(0, |m| m.len() >> 20);
    say(&format!("ps5: linked {} ({mb} MB, {:.0}s)", elf.display(), t0.elapsed().as_secs_f64()));
    // 4. the console's executable, signed, and the title folder (the kit's native tool is this system's: Grapnel's kit
    // carries Windows')
    if !kit.native_tool().is_file() {
        return Err(format!("the PS5 kit has no {} for this system", kit.native_tool().display()));
    }
    let tool = arg(&kit.native_tool());
    let eboot_elf = work.join("eboot.elf");
    let mut c = vec![tool.clone(), "link".into(), "--in".into(), arg(&elf), "--out".into(), arg(&eboot_elf)];
    c.extend(["--stub-dir".into(), arg(&lib)]);
    for s in &stubs {
        c.extend(["--stub".into(), arg(s)]);
    }
    c.extend(["--module-sdk", "0x02000009", "--companion-sdk", "0x08050001", "--file-name", "eboot.elf"].map(String::from));
    run(&c, log)?;
    let app = t.out.join(TITLE_ID);
    if app.exists() {
        std::fs::remove_dir_all(&app).map_err(|e| io(&app, e))?;
    }
    for d in ["sce_sys", "sce_module"] {
        std::fs::create_dir_all(app.join(d)).map_err(|e| io(&app.join(d), e))?;
    }
    let eboot = app.join("eboot.bin");
    run(&[tool.clone(), "self".into(), "--sign".into(), "--in".into(), arg(&eboot_elf), "--out".into(), arg(&eboot)]
        .into_iter()
        .chain(["--magic".into(), "0x1D3D154F".into()])
        .collect::<Vec<String>>(), log)?;
    run(&[tool, "self".into(), "--inspect".into(), "--file".into(), arg(&eboot)], log)?;
    let flexible = std::env::var("HOOKSHOT_PS5_FLEXIBLE_MB").ok().and_then(|v| v.trim().parse().ok()).unwrap_or(FLEXIBLE_MB);
    if !(2..=1024).contains(&flexible) {
        return Err(format!("HOOKSHOT_PS5_FLEXIBLE_MB: 2 to 1024 (MiB), not {flexible}"));
    }
    let param = app.join("sce_sys/param.json");
    std::fs::write(&param, param_json(flexible)).map_err(|e| io(&param, e))?;
    // (the home screen's art, which the console copies when the title is registered: the tile's icon0.png, and pic0.dds
    // as both pic0.dds and pic1.dds, the console wanting both, as Grapnel Shot's builder puts them (grapnel_core.py
    // TITLE_ART); assets/ps5/grapnel-next/: Grapnel's icon and background picture in silver on violet, marked NEXT, apart from Grapnel
    // Shot's gold)
    let art = t.root.join("assets/ps5/grapnel-next");
    for (from, to) in [("icon0.png", "icon0.png"), ("pic0.dds", "pic0.dds"), ("pic0.dds", "pic1.dds")] {
        let (src, dst) = (art.join(from), app.join("sce_sys").join(to));
        std::fs::copy(&src, &dst).map_err(|e| io(&src, e))?;
    }
    let prx = kit.vk.join("runtime/libc.prx");
    let bytes = std::fs::read(&prx).map_err(|e| io(&prx, e))?;
    let want = std::fs::read_to_string(prx.with_extension("prx.sha256")).unwrap_or_default();
    let got = {
        use sha2::Digest;
        format!("{:x}", sha2::Sha256::digest(&bytes))
    };
    if want.split_whitespace().next() != Some(got.as_str()) {
        return Err(format!("{} does not match its sha256", prx.display()));
    }
    std::fs::write(app.join("sce_module/libc.prx"), &bytes).map_err(|e| io(&app, e))?;
    // 5. the storage broker (host/posix/ps5_broker_payload.c), a payload of its own beside the eboot (off unless
    // HOOKSHOT_PS5_BROKER=1 for this title: host/hos_main.c, stage 5)
    let broker = t.root.join("host/posix/ps5_broker_payload.c");
    if broker.is_file() {
        let bo = obj.join("hookshot-broker.o");
        let mut c = vec![cc.clone()];
        c.extend(strs(kit.section(&["compile", "c", "before"])).into_iter().filter(|a| !a.starts_with("-l")));
        c.extend(["-O2", "-Wall", "-Wextra", "-pthread", "-fno-ident"].map(String::from));
        c.extend([format!("-I{}", arg(&t.root.join("host/posix"))), "-c".into(), arg(&broker), "-o".into(), arg(&bo)]);
        c.extend(strs(kit.section(&["compile", "c", "after"])));
        run(&c, log)?;
        let out = app.join("hookshot-broker.elf");
        let places = [("{obj}", arg(&bo)), ("{out}", arg(&out))];
        let link: Vec<String> = strs(kit.section(&["broker_link"]))
            .into_iter()
            .map(|a| places.iter().fold(a, |a, (k, v)| a.replace(k, v)))
            .collect();
        run(&lld_case("pie+script", link), log)?;
    }
    let size = std::fs::metadata(&eboot).map_or(0, |m| m.len());
    say(&format!("ps5: ==> {TITLE_ID} ({TITLE_NAME}): {}, eboot.bin {size} bytes", app.display()));
    Ok(app)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A small ELF file: a weak reference `maybe`, a reference `other`, a local `inner`, a definition `here`, a file's own entry and the
    /// empty first one; `counted`: the number of its sections in the header, else (more than the header can say) in the first section.
    fn elf(kind: u32, counted: bool) -> Vec<u8> {
        let names = b"\0maybe\0other\0inner\0here\0a.c\0";
        let at = |n: &str| names.windows(n.len()).position(|w| w == n.as_bytes()).unwrap() as u32;
        let mut symbols = vec![0u8; 24];
        for (name, info, index) in
            [("maybe", 0x20, 0u16), ("other", 0x10, 0), ("inner", 0x02, 1), ("here", 0x12, 1), ("a.c", 0x04, 0xfff1)]
        {
            symbols.extend(at(name).to_le_bytes());
            symbols.extend([info, 0]);
            symbols.extend(index.to_le_bytes());
            symbols.extend([0u8; 16]);
        }
        let headers = 64 + names.len() + symbols.len();
        let mut d = b"\x7fELF\x02\x01\x01".to_vec();
        d.resize(64, 0);
        d[0x28..0x30].copy_from_slice(&(headers as u64).to_le_bytes());
        d[0x3a..0x3c].copy_from_slice(&64u16.to_le_bytes());
        d[0x3c..0x3e].copy_from_slice(&(if counted { 3u16 } else { 0 }).to_le_bytes());
        d.extend(names);
        d.extend(&symbols);
        for (kind, offset, size, link) in [
            (0, 0, if counted { 0 } else { 3 }, 0),
            (3, 64, names.len(), 0),
            (kind, 64 + names.len(), symbols.len(), 1u32),
        ] {
            let mut s = [0u8; 64];
            s[4..8].copy_from_slice(&u32::to_le_bytes(kind));
            s[24..32].copy_from_slice(&(offset as u64).to_le_bytes());
            s[32..40].copy_from_slice(&(size as u64).to_le_bytes());
            s[40..44].copy_from_slice(&link.to_le_bytes());
            d.extend(s);
        }
        d
    }

    fn list(d: &[u8], dynamic: bool) -> String {
        let mut out = vec![];
        elf_symbols(d, dynamic, &mut out);
        out.iter().map(|(n, k)| format!("{n}:{k}")).collect::<Vec<_>>().join(" ")
    }

    #[test]
    fn an_objects_symbols_are_read_without_nm() {
        const ALL: &str = "maybe:w other:U inner:T here:T";
        assert_eq!(list(&elf(2, true), false), ALL);
        assert_eq!(list(&elf(2, false), false), ALL);
        assert_eq!(list(&elf(11, true), true), ALL);
        assert_eq!(list(&elf(11, true), false), "");
        assert_eq!(list(b"BC\xc0\xde", false), "");
        let mut cut = elf(2, true);
        cut.truncate(cut.len() - 40);
        assert_eq!(list(&cut, false), "");
    }

    #[test]
    fn a_weak_reference_nothing_defines_is_found() {
        let dir = std::env::temp_dir().join(format!("ps5-symbols-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (object, archive, shared) = (dir.join("a.o"), dir.join("b.a"), dir.join("c.so"));
        std::fs::write(&object, elf(2, true)).unwrap();
        assert_eq!(weak_undefined(std::slice::from_ref(&object), &[]).unwrap(), ["maybe"]);
        // (the archive's second member, after one of an odd size, defines it)
        let mut d = b"!<arch>\n".to_vec();
        let mut defines = elf(2, true);
        defines[64 + 28 + 24 + 6] = 1; // (`maybe`'s section)
        for (name, body) in [("odd/", b"x\n;".to_vec()), ("b.o/", defines.clone())] {
            d.extend(format!("{name:<16}{:<12}{:<6}{:<6}{:<8}{:<10}`\n", 0, 0, 0, 644, body.len()).into_bytes());
            d.extend(&body);
            if body.len() % 2 == 1 {
                d.push(b'\n');
            }
        }
        std::fs::write(&archive, &d).unwrap();
        assert_eq!(weak_undefined(std::slice::from_ref(&object), std::slice::from_ref(&archive)).unwrap(), Vec::<String>::new());
        std::fs::write(&shared, elf(11, true)).unwrap();
        assert_eq!(weak_undefined(std::slice::from_ref(&object), std::slice::from_ref(&shared)).unwrap(), ["maybe"]);
        std::fs::write(&shared, b"text").unwrap();
        assert!(weak_undefined(std::slice::from_ref(&object), std::slice::from_ref(&shared)).is_err());
        d.truncate(d.len() - 9);
        std::fs::write(&archive, &d).unwrap();
        assert!(weak_undefined(std::slice::from_ref(&archive), &[]).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// The real link's files (`LONGSHOT_PS5_LINK_FILES`, one a line, `=` before the ones linked against): as its log says it.
    #[test]
    fn a_real_links_weak_references() {
        let Some(list) = std::env::var_os("LONGSHOT_PS5_LINK_FILES") else { return };
        let (mut ours, mut others) = (vec![], vec![]);
        for l in std::fs::read_to_string(list).unwrap().lines() {
            match l.strip_prefix('=') {
                Some(p) => others.push(PathBuf::from(p)),
                None => ours.push(PathBuf::from(l)),
            }
        }
        println!("weak references set to 0: {}", weak_undefined(&ours, &others).unwrap().join(" "));
    }
}
