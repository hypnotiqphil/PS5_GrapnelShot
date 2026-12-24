/* Horizon OS layer, native host: process start and boot.

   What rtld and nn::init::Start do on hardware (see ports/zelda-totk/PORT.md, "How the game starts"), done here:
   map the guest window, load the relocated image (nx_image.py already linked it), make this host thread the
   guest main thread, run every module's DT_INIT in rtld's order (the SDK crt's _init: TLS registration with musl,
   then the module's constructors), then nninitStartup and nnMain.

   Usage: <game>.exe [image.bin] [--romfs <dir>] [--user <dir>] [--trace] [--prepare-shaders] [--compile-shaders all|most]
   Environment: HOS_TRACE=1 (log HLE calls), HOS_MEMORY_MB (memory the game is told it has),
                HOS_NVN_CONTINUE=1 (go on past nvnBootstrapLoader). */
#include "hos.h"
#include "romfs.h"
#include "romfs_index.h"
#ifdef TRACY_ENABLE
#include "hos_tracy.h"
#endif
#ifdef TRACY_ENABLE
/* (LONGSHOT_TRACY: the profiler's client, started by the game's main: host/hos_tracy.h) */
int hos_tracy_started;
void hos_tracy_start(void) {
    ___tracy_startup_profiler();
    hos_tracy_started = 1;
}
#endif
#ifndef LONGSHOT_ENV_H   /* (env_on: the switches' one rule) */
#include "../gpu/vk/compat/longshot_env.h"
#endif
#include "hos_paths.h"
#include "../game/game.h"   /* (the game's hooks: its start, its folder's layout, the mods, the widescreen picture) */
#include "sandbox.h"        /* (the process sandbox: hos_sandbox_start in main, hos_sandbox_log in game_main) */
#include "options_path.h"
#include "save_dir.h"       /* (the profile's saves/: the run's save folder, refused at the start when unusable) */
#include "start_timeline.h"   /* (the start-up timeline's marks) */
#include "builder_channel.h"   /* (the builder's channel: the game runs only with one) */
#include "prepare_args.h"   /* (the supervised --prepare-shaders run's arguments) */
#include "hos_wide_size.h"   /* (the widescreen picture's size, shared with the Insert menu) */
#include "game_settings.h"   /* (the Aspect ratio as the run started: HOS_SETTING_START) */
#include "ws_floor.h"        /* (the game's memory kept in RAM: HOS_WS_FLOOR_MB) */
#include "../gpu/vk/vk_api.h"
#include "longshot_profile.h"
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
const char *hos_version(void);   /* (host/version.c: the one file builder/crates/build-compile gives the version to) */
#ifndef LONGSHOT_VERSION   /* (a test that cuts a piece of this file out may give its own) */
#define LONGSHOT_VERSION hos_version()
#endif

#if defined(_WIN32) || defined(__EMSCRIPTEN__)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>
#else
#include <windows.h>   /* (linux: host/posix's) */
#include <sys/mman.h>
#ifdef __linux__
#include <dirent.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/sendfile.h>
#include <sys/sysinfo.h>
#endif
#ifdef __PROSPERO__
#include "ps5.h"   /* (host/posix/ps5.h: the console's memory, paths and exit) */
#include <stdarg.h>
#include <sys/stat.h>
/* (ps5) The boot test's entry (scripts/ps5/boot, linked only into the title nx2/build.py --runtime makes: no game code). When
   it is there, main runs it in place of the game, after the same start (stages 1 to 5 below). Weak: the game's eboot has
   none, and its link sets it to 0 (nx2/toolchain_ps5.py link_title) */
int hos_ps5_boot(int argc, char **argv) __attribute__((weak));
/* (ps5) The storage broker (host/posix/ps5_broker.h, the platform layer's: Forever's ps5/writebroker adapted, the open
   sibling of Savage Wind's storagebroker.elf): a payload process that makes the title's large writes outside the
   console's write throttle and sees /data whatever the sandbox has. Started at stage 5 below, before anything is written
   in the data root, when the root is a data folder it serves (/data/grapnel; lot 80: /data/hookshot when that one is used in
   place) (HOOKSHOT_PS5_BROKER=0 in hookshot_env.txt: not): WriteFile's and
   stdio's writes of 16 KiB or more there then go through it, and it outlives the title (a payload sent to the console's
   ELF loader on 127.0.0.1:9021) */
#include "ps5_broker.h"   /* (and host/posix/ps5_data_folder.h, the data folders' names) */
#include "ps5_game_file.h"   /* (lot 88: HOOKSHOT_PS5_NUP, the game file on another drive) */
/* (ps5) main's stage lines: what a console run says first, in klog (prefix [hookshot]), kept here for the boot test's file.
   docs/ps5-port.md and dist/README-console.md list what each says */
char hos_ps5_stages[4096];
static void ps5_stage(const char *fmt, ...) {
    char line[1000];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    fprintf(stderr, "%s\n", line);
    fflush(stderr);
    const size_t at = strlen(hos_ps5_stages);
    snprintf(hos_ps5_stages + at, sizeof hos_ps5_stages - at, "%s\n", line);
    hos_ps5_trail("%s", line);   /* (and in hookshot_stages.txt, written through at once: host/posix/ps5_early.c) */
}
/* (ps5) A step of the start in the stage trail (hookshot_stages.txt, host/posix/ps5_early.c): a launch that powers the console
   off still says by its last line how far it got. HOS_TRAIL_MEM adds the free flexible and direct memory */
#define HOS_TRAIL(...) hos_ps5_trail(__VA_ARGS__)
#define HOS_TRAIL_MEM(fmt, ...) do { char trail_mem_[200]; \
        hos_ps5_trail(fmt "%s", ##__VA_ARGS__, hos_ps5_trail_memory(trail_mem_, sizeof trail_mem_)); } while (0)
static double trail_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec * 1e3 + (double)t.tv_nsec / 1e6;
}
#else
/* (Grapnel Shot Next: the console's stage trail is the console's alone; elsewhere its lines are nothing, as main uses one
   outside the console's own parts) */
#define HOS_TRAIL(...) ((void)0)
#define HOS_TRAIL_MEM(...) ((void)0)
#endif
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <sys/stat.h>
#endif
#ifndef HOS_TRAIL   /* (Windows, which has none of the block above: nothing there either) */
#define HOS_TRAIL(...) ((void)0)
#define HOS_TRAIL_MEM(...) ((void)0)
#endif
#include "steam_shader_env.h"
#include "hos_atomic_file.h"   /* (the files the saves' move copies, saves-moved.txt and the stand-ins' clean-up: whole or not at all) */
/* (linux) the separator of the paths the executable's folder is joined with */
#ifdef _WIN32
#define SEP 92
#define SEP_S "\\"
#else
#define SEP '/'
#define SEP_S "/"
#endif


#ifdef A64_MEM_ZERO
/* web: guest address = wasm address; the guest window is wasm memory below the host's data (-sGLOBAL_BASE) */
extern char __global_base;
uint64_t hos_space_end;
#define GUEST_SPACE (hos_space_end)
#else
#define GUEST_SPACE HOS_GUEST_SPACE
#endif
#define IMAGE_BASE hos_image_base   /* (the lift's: Eden's layout) */

#ifdef _WIN32
static void no_power_throttling(void) {
    if (env_on("HOS_POWER_THROTTLING")) return;
    typedef BOOL(WINAPI * SetInfo)(HANDLE, int, LPVOID, DWORD);
    SetInfo set = (SetInfo)(void *)GetProcAddress(GetModuleHandleA("kernel32.dll"), "SetProcessInformation");
    if (!set) return;
    struct { ULONG version, control, state; } s = {1, 0x1 | 0x4, 0};
    if (!set(GetCurrentProcess(), 4, &s, sizeof s)) {
        s.control = 0x1;
        set(GetCurrentProcess(), 4, &s, sizeof s);
    }
}
#endif

#ifdef _WIN32
/* (longshot) The game's memory kept in RAM under memory pressure: a soft working-set minimum (host/ws_floor.h, HOS_WS_FLOOR_MB) */
static void ws_floor(void) {
    uint64_t mb, ram_mb;
    unsigned long err;
    /* (system/memory-settings:ws_floor_mb, HOS_WS_FLOOR_MB's: 0 Auto, n + 1 n MB, as the switch's text ws_floor_mb reads) */
    const int set = HOS_SETTING_START(ws_floor_mb, 0);
    char asked[16];
    if (set > 0) snprintf(asked, sizeof asked, "%d", set - 1);
    const int r = ws_floor_apply(set > 0 ? asked : NULL, &mb, &ram_mb, &err);
    if (r > 0)
        hos_log("mem: the working set's minimum is %llu MB of the PC's %llu MB: Windows keeps that much of the game in RAM before "
                "it trims below it (HOS_WS_FLOOR_MB=0: Windows' own)", (unsigned long long)mb, (unsigned long long)ram_mb);
    else if (!r)
        hos_log("mem: the working set's minimum is Windows' own (HOS_WS_FLOOR_MB=0)");
    else
        hos_log("mem: a working set minimum of %llu MB was refused (error %lu): Windows' own stays", (unsigned long long)mb, err);
}
#endif

int hos_game_is_mkw(void) { return !strcmp(hos_main_build_id, "d00e4f399e411d0613aa8d26b1c02fef"); }

/* nn_fs.c */
extern const char *hos_romfs_dir, *hos_user_dir;

#ifdef __PROSPERO__
/* (ps5, Grapnel Shot Next) Where the console's RomFS comes from. Longshot 4 reads it in place from the player's .nup through
   the index the builder wrote (longshot_romfs.idx beside image.bin: host/romfs_index.h); the index names the .nup where the
   PC had it, so the console says which copy it reads (hos_romfs_index_nup_here), checked against the index as any .nup is:
   --nup, else HOOKSHOT_PS5_NUP in hookshot_env.txt (another drive; host/posix/ps5_game_file.h), else game.nup in the data
   folder. A romfs/ folder in the data folder comes first, as on a PC. game_main opens the index after these stages */
static int ps5_file_there(const char *path) {
    struct stat st;
    return stat(path, &st) == 0 && S_ISREG(st.st_mode);
}
static char ps5_game_chose[900];   /* (lot 88: how the game file was chosen, for stage 4's line) */
static char ps5_game_missing_line[1200];
/* (lot 88) when there is no game data at all, what the launch screen says (gpu/vk/vk_launcher.cpp shows it and does not
   start the game, which stopped later without a word) */
int hos_ps5_game_missing(char *buf, size_t cap) {
    if (!ps5_game_missing_line[0]) return 0;
    if (buf && cap) snprintf(buf, cap, "%s", ps5_game_missing_line);
    return 1;
}
static void ps5_game_file_stage(int argc, char **argv) {
    const char *root = hos_ps5_data_root();
    const char *nup = NULL;
    for (int i = 1; i + 1 < argc; i++) if (!strcmp(argv[i], "--nup")) nup = argv[i + 1];
    static char chosen[MAX_PATH];
    char romfs[MAX_PATH], beside[MAX_PATH], index[MAX_PATH];
    snprintf(romfs, sizeof romfs, "%s/romfs", root);
    snprintf(beside, sizeof beside, "%s/game.nup", root);
    {   /* (the index beside image.bin: data/ when the folder has the PC's layout, data/image.bin; else the folder itself,
           as game_main finds them) */
        char image[MAX_PATH];
        snprintf(image, sizeof image, "%s/data/image.bin", root);
        if (!ps5_file_there(image)) snprintf(image, sizeof image, "%s/image.bin", root);
        if (!hos_romfs_index_beside(image, index, sizeof index)) snprintf(index, sizeof index, "%s/longshot_romfs.idx", root);
    }
    struct stat st;
    if (stat(romfs, &st) == 0 && S_ISDIR(st.st_mode)) {
        ps5_stage("ps5: stage 4 game file: none; the folder %s", romfs);
        return;
    }
    if (nup) {
        snprintf(chosen, sizeof chosen, "%s", nup);
        snprintf(ps5_game_chose, sizeof ps5_game_chose, "--nup %s", nup);
    } else {
        int from_setting = 0;
        snprintf(chosen, sizeof chosen, "%s",
                 ps5_game_file_choose(getenv("HOOKSHOT_PS5_NUP"), beside, ps5_file_there, &from_setting, ps5_game_chose,
                                      sizeof ps5_game_chose));
    }
    hos_romfs_index_nup_here = chosen;
    if (!ps5_file_there(index)) {
        snprintf(ps5_game_missing_line, sizeof ps5_game_missing_line, "%s is not there: send the game's files from the builder "
                 "again (it is made with image.bin)", index);
        ps5_stage("ps5: stage 4 game file: NONE: %s: the launch screen says so and the game does not start", ps5_game_missing_line);
    } else if (!ps5_file_there(chosen)) {
        snprintf(ps5_game_missing_line, sizeof ps5_game_missing_line, "%s", ps5_game_chose);
        ps5_stage("ps5: stage 4 game file: NONE: %s: the launch screen says so and the game does not start", ps5_game_chose);
    } else {
        const double gb = stat(chosen, &st) == 0 ? (double)st.st_size / (1u << 30) : -1;
        ps5_stage("ps5: stage 4 game file: %s, %.2f GiB, on %s (%s); read through %s", chosen, gb, ps5_game_file_volume(chosen),
                  ps5_game_chose, index);
    }
}
/* (lot 88) Whether the driver's shader cache folder can be written: the driver opens its files to read and write
   (O_RDWR | O_CREAT), and a folder it cannot write leaves it with no cache at all (every shader compiled in play). Its folder is
   the title's, /app0/radv-shader-cache, unless the settings name another (MESA_SHADER_CACHE_DIR): with the title on the
   extended storage, /app0 is that drive's folder. A small file made and removed; the line says what happened */
static void ps5_cache_folder_probe(void) {
    const char *named = getenv("MESA_SHADER_CACHE_DIR");
    char dir[700], probe[760];
    snprintf(dir, sizeof dir, "%s", named && *named ? named : "/app0/radv-shader-cache");
    struct stat st;
    const int there = stat(dir, &st) == 0 && S_ISDIR(st.st_mode);
    snprintf(probe, sizeof probe, "%s/.grapnel-write-check", there ? dir : "/app0");
    const int fd = open(probe, O_CREAT | O_WRONLY | O_TRUNC, 0666);
    const int err = fd < 0 ? errno : 0;
    if (fd >= 0) close(fd), unlink(probe);
    if (fd >= 0)
        ps5_stage("ps5: stage 4 driver cache folder: %s%s: writable (%s)", dir, there ? "" : " (not there yet: /app0 tried)",
                  named && *named ? "MESA_SHADER_CACHE_DIR" : "the title's folder");
    else
        ps5_stage("ps5: stage 4 driver cache folder: %s%s: NOT WRITABLE (errno %d): the driver cannot open its shader cache "
                  "there; put the folder radv-shader-cache in %s and MESA_SHADER_CACHE_DIR=%s/radv-shader-cache "
                  "in hookshot_env.txt", dir, there ? "" : " (not there: /app0 tried)", err, hos_ps5_data_root(), hos_ps5_data_root());
}
#endif

/* HOS_LARGE_PAGES=1 (experiment): the guest window in 2 MB pages, for fewer TLB misses (the game touches hundreds of MB
   of scattered heap; 4 KB pages cover only ~12 MB of it in the CPU's TLB). The whole window is then physical memory at
   once (4 GB, locked), and Windows needs the account to hold "Lock pages in memory" (SeLockMemoryPrivilege, Local
   Security Policy > User Rights Assignment; log off and on after): without it this logs why and uses normal pages. */
int hos_large_pages;   /* (hos_mem.c: freed pages are not discarded then) */
#if defined(_WIN32) && !defined(A64_MEM_ZERO)
#pragma comment(lib, "advapi32.lib")   /* (the token privilege calls) */
static void *reserve_large(SIZE_T size) {
    HANDLE token;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, &token)) return NULL;
    TOKEN_PRIVILEGES tp = {0};
    tp.PrivilegeCount = 1;
    tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED;
    const BOOL looked = LookupPrivilegeValueA(NULL, "SeLockMemoryPrivilege", &tp.Privileges[0].Luid);
    const BOOL adjusted = looked && AdjustTokenPrivileges(token, FALSE, &tp, 0, NULL, NULL);
    const DWORD err = GetLastError();
    CloseHandle(token);
    if (!adjusted || err == ERROR_NOT_ALL_ASSIGNED) {
        hos_log("mem: HOS_LARGE_PAGES: this account does not hold SeLockMemoryPrivilege (\"Lock pages in memory\"): "
                "normal pages");
        return NULL;
    }
    const SIZE_T large = GetLargePageMinimum();
    if (!large || size % large) return NULL;
    void *p = VirtualAlloc((void *)A64_HOST_BASE, size, MEM_RESERVE | MEM_COMMIT | MEM_LARGE_PAGES, PAGE_READWRITE);
    if (!p) hos_log("mem: HOS_LARGE_PAGES: %llu MB of large pages not available (error %lu): normal pages",
                    (unsigned long long)(size >> 20), GetLastError());
    return p;
}
#endif

#if !defined(_WIN32) && !defined(A64_MEM_ZERO)
extern int hos_guest_memfd;   /* (below) */
#endif
/* The guest window lives at the constant A64_HOST_BASE (rt/a64.h), so lifted code never loads its base. */
static int reserve_guest(void) {
#if defined(A64_MEM_ZERO)
    hos_space_end = (uint64_t)(uintptr_t)&__global_base & ~0xFFFFULL;
    return hos_space_end >= (1ULL << 30);
#elif defined(_WIN32)
    /* Committed but untouched pages cost no physical memory. Not write-watched: lifted stores and host writes mark
       their pages themselves (the soft write watch, rt/a64.h A64_MARK), and the renderer reads those marks. */
    if (env_on("HOS_LARGE_PAGES") && reserve_large(GUEST_SPACE) == (void *)A64_HOST_BASE) {
        hos_large_pages = 1;
        hos_log("mem: the guest window is in large pages (%llu MB)", (unsigned long long)(GUEST_SPACE >> 20));
        return 1;
    }
    /* mkw-recomp: 512 GB reserved, committed as the runtime hands memory out (hos_commit) or on first touch */
    void hos_commit_init(void);
    hos_commit_init();
    return VirtualAlloc((void *)A64_HOST_BASE, GUEST_SPACE, MEM_RESERVE, PAGE_NOACCESS) == (void *)A64_HOST_BASE;
#elif defined(__PROSPERO__)
    /* (ps5) Reserved whole at A64_HOST_BASE (0x7C_0000_0000: the console grants nothing at or above 0xFC_0000_0000), backed with
       direct memory in 64 KiB units as Windows commits: what the runtime hands out (hos_commit) and, on first touch, the
       rest (mkw_glue.c commit_on_touch, through host/posix's VirtualAlloc). No write watch: the soft one marks pages
       (A64_WRITE_TRACK), as on Linux. Whether 512 GiB is granted in one reservation is phase 4's first probe
       (docs/ps5-port.md, "Memory") */
    void hos_commit_init(void);
    hos_commit_init();   /* (commit on first touch, and the crash report) */
    return hos_ps5_guest_reserve(A64_HOST_BASE, GUEST_SPACE);
#else
    /* (linux) the whole window readable and writable at once, its pages made as they are first touched (no commit
       step: MAP_NORESERVE). Decommitting is madvise (host/posix/win32_posix.c VirtualFree): the pages read as zero. */
    void hos_commit_init(void);
    hos_commit_init();   /* (the crash report) */
    /* The window is a memfd's, shared, so the Vulkan back end can hand the GPU the game's own pages as a dma-buf
       (udmabuf, gpu/vk/vk_memory.cpp import_dma_buf) instead of a host pointer: amdgpu checks every page of a host-pointer
       import again at each command submission, 15-45 ms a submission in Kokiri Forest. Pages of a shared mapping are freed
       with MADV_REMOVE, not MADV_DONTNEED (hos_posix_guest_discard). HOS_GUEST_MEMFD=0: anonymous memory, as before */
    {
        /* (only where /dev/udmabuf can be opened: a shared mapping's pages cannot be host-pointer imports (RADV:
           VK_ERROR_INVALID_EXTERNAL_HANDLE), so a pool udmabuf refused would be no import at all. A pool larger than udmabuf's
           size_limit_mb (64 MB unless raised) is imported as several dma-bufs bound into one sparse buffer, so no setting is
           needed. system/memory-settings:guest_memfd On (HOS_GUEST_MEMFD=1): the memfd all the same; Off (=0): anonymous) */
        const int asked = HOS_SETTING_START(guest_memfd, 0);   /* (0 Auto, 1 Off, 2 On) */
        int usable = 0;
        {
            const int u = open("/dev/udmabuf", O_RDWR | O_CLOEXEC);
            if (u < 0 && (errno == EACCES || errno == EPERM)) {
                const int err = errno;
                static int warned;
                if (!warned) {
                    warned = 1;
                    const char *warning = "WARNING: /dev/udmabuf permission denied; GPU imports may be slower, especially on AMD/RADV. "
                        "Ask your administrator for access via its device group or a device-specific udev rule "
                        "(see https://longshot.magicbean.dev/settings/advanced/, udmabuf). Do not run the game as root.";
                    hos_log("%s (%s)", warning, strerror(err));
                }
            }
            if (u >= 0) {
                close(u);
                /* usable whatever size_limit_mb says: the renderer reads the limit itself and takes udmabuf's
                   default, 64 MB, when it can't (gpu/vk/vk_memory.cpp import_dma_buf), and a limit too small only makes more
                   dma-bufs. A Flatpak's or Steam's container shows /dev/udmabuf but not /sys/module */
                FILE *f = fopen("/sys/module/udmabuf/parameters/size_limit_mb", "r");
                if (f)
                    fclose(f);
                else
                    hos_log("mem: udmabuf's size_limit_mb cannot be read (in a container?): its default, 64 MB, assumed");
                usable = 1;
            }
            if (!usable && !asked)
                hos_log("mem: guest memory stays host-pointer imports for the GPU (slow submissions on AMD): "
                        "/dev/udmabuf cannot be opened");
        }
        if (asked ? asked == 2 : usable) {
            const int fd = (int)syscall(SYS_memfd_create, "longshot-guest", 1u /* MFD_CLOEXEC */ | 2u /* MFD_ALLOW_SEALING */);
            if (fd >= 0 && ftruncate(fd, (off_t)GUEST_SPACE) == 0) {
                fcntl(fd, 1033 /* F_ADD_SEALS */, 0x0002 /* F_SEAL_SHRINK */ | 0x0004 /* F_SEAL_GROW */);
                void *p = mmap((void *)A64_HOST_BASE, GUEST_SPACE, PROT_READ | PROT_WRITE,
                               MAP_SHARED | MAP_FIXED_NOREPLACE | MAP_NORESERVE, fd, 0);
                if (p == (void *)A64_HOST_BASE) {
                    hos_guest_memfd = fd;
                    hos_log("mem: the guest window is a memfd's (%d), shared with the GPU as dma-bufs", fd);
                    return 1;
                }
                if (p != MAP_FAILED) munmap(p, GUEST_SPACE);
            }
            if (fd >= 0) close(fd);
            hos_log("mem: no memfd for the guest window (errno %d): anonymous memory", errno);
        }
    }
    if (mmap((void *)A64_HOST_BASE, GUEST_SPACE, PROT_READ | PROT_WRITE,
             MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE | MAP_NORESERVE, -1, 0) != (void *)A64_HOST_BASE)
        return 0;
    /* no transparent huge pages in the guest window: the renderer imports its pools as userptr memory, and every
       collapse khugepaged makes in them changes their mappings, which the kernel answers by pinning the pages again at the
       next submission: ~250 ms a submit on RADV while the GPU sits idle. HOS_THP=1: allowed */
    if (!env_on("HOS_THP")) madvise((void *)A64_HOST_BASE, GUEST_SPACE, MADV_NOHUGEPAGE);
#ifdef __linux__
    /* (HOS_NO_THP=1, experiment: none outside the window either. With THP "always" 400-450 MB of the host heap's and the binary's bss are huge
       pages, each resident whole when any of its 2 MB is touched) */
    if (env_on("HOS_NO_THP")) prctl(PR_SET_THP_DISABLE, 1, 0, 0, 0);
#endif
    return 1;
#endif
}

#if !defined(_WIN32) && !defined(A64_MEM_ZERO)
/* the guest window's memfd for the Vulkan back end (-1: anonymous memory), and freeing guest pages so that
   they read as zero again on either kind of mapping */
int hos_guest_memfd = -1;
int hos_posix_guest_memfd(void) { return hos_guest_memfd; }
#ifdef __PROSPERO__   /* (ps5: the units wholly inside go back to the direct pool, and read as zero when touched again) */
int hos_posix_guest_discard(void *p, size_t n) { return hos_ps5_guest_decommit(p, n); }
#else
int hos_posix_guest_discard(void *p, size_t n) {
    return madvise(p, n, hos_guest_memfd >= 0 ? MADV_REMOVE : MADV_DONTNEED);
}
#endif
#endif

/* The guest window, for the renderer (MkwVkHost.guest_base and guest_size, host/rx_backend.c). */
uint8_t *hos_guest_base(void) { return A64_MEM; }
uint64_t hos_guest_size(void) { return GUEST_SPACE; }

/* Call guest code at `addr` as a fresh call from the top of the main thread's stack, with whatever arguments the
   caller put in x0-x7 (call_guest clears x0 and x1 first; call_guest_args keeps them). */
static void call_guest_args(Ctx *c, uint64_t addr, uint64_t sp, const char *what) {
    A64Fn f = hos_game_lookup(addr);
    if (!addr || !f) hos_fatal(c, "%s: no function at %#llx", what, (unsigned long long)addr);
    hos_log("boot: %s (%#llx)", what, (unsigned long long)addr);
    c->x[30] = 0;
    c->x[31] = sp;
    void hos_mem_checkpoint(const char *what);
    hos_mem_checkpoint(what);
    f(c);
}
static void call_guest(Ctx *c, uint64_t addr, uint64_t sp, const char *what) {
    c->x[0] = c->x[1] = 0;
    call_guest_args(c, addr, sp, what);
}

/* (longshot) The user folder: the builder's choice, said in its hello (build_core::user_folder, every start, confined or
   not: --user, else the working folder's user/ for a game started with an image named, else $XDG_DATA_HOME/longshot or
   %APPDATA%\Longshot, an older build's user/ beside the program moved in by the builder first, its journaled move and
   its cut states settled there). The game never moves its saves: a confined game could not, and one place decides.
   Taken before the sandbox (host/sandbox_linux.c, host/sandbox_windows.c): game_main keeps it. Its log lines go to the
   stderr the game was started with: the log is not open yet */
static void user_dir_early(void) {
    static char said[HOS_PATH_CAP];
    if (game_builder_said("user", said, sizeof said) > 0) hos_user_dir = said;
}

/* (longshot) What a write of a setting that a kill cut left (host/hos_atomic_file.h), at the start, before the game reads any
   setting: a "<name>.hosnew" beside the setting. language.txt is the game folder's (a game from before wrote it); mouse_sens.txt is the user folder's; the
   settings file is where the builder chose it (host/options_path.c: the profile's, else the game folder's). */
static void recover_writes(void) {
    char path[HOS_PATH_CAP];
    const DWORD len = hos_game_path_a(path, HOS_PATH_CAP);
    char *slash = len ? strrchr(path, SEP) : NULL;
    if (slash) {
        snprintf(slash + 1, (size_t)(path + HOS_PATH_CAP - slash - 1), "%s", hos_organized_build() ? "config/language.txt" : "language.txt");
        hos_atomic_remove_stale(path);
    }
    if (hos_options_file()[0]) hos_atomic_remove_stale(hos_options_file());
    snprintf(path, sizeof path, "%s" SEP_S "mouse_sens.txt", hos_user_dir);
    hos_atomic_remove_stale(path);
}

#ifdef __PROSPERO__
/* (grapnel next) The console's settings file, hookshot_env.txt in the data root: on a PC 4.1's builder resolves
   longshot_env.txt into the game's environment when it starts the game; the console starts the game from its home
   screen, with no builder, so the game reads the file itself as Grapnel 0.2.6 did (its loader, every line taken) */
static int load_longshot_env(void) {   /* (the settings it set; -1: no file) */
    int set = 0;
    char path[MAX_PATH + 32];
    const char *other = getenv("HOS_ENV_FILE");
    if (other && *other) {
        snprintf(path, sizeof path, "%s", other);
    } else {
        DWORD n = hos_game_path_a(path, MAX_PATH);
        while (n && path[n - 1] != 92 && path[n - 1] != 47) n--;
        memcpy(path + n, HOS_NAME_PREFIX "_env.txt", 17);   /* (ps5: hookshot_env.txt, hos_paths.h) */
    }
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    /* The environment the game was started with wins over the file: a switch set for one launch (HOS_FULLSCREEN=0 in a
       shell, a script's RX_VK_PACE=1) beats the same name saved in the file. The file's own later lines still replace its
       earlier ones: the names it set are kept here (for the whole run: a second read sets them again), so they are not taken
       for the environment's */
    static char from_file[256][128];   /* (names of up to 127 characters; a file with more names than this has its later
                                          lines for the names past it taken as the environment's, logged as left out) */
    static int from_file_n;
    char line[512];
    while (fgets(line, sizeof line, f)) {
        char *s = line;
        if ((unsigned char)s[0] == 0xEF && (unsigned char)s[1] == 0xBB && (unsigned char)s[2] == 0xBF) s += 3;   /* (Notepad's BOM) */
        while (*s == ' ' || *s == 9) s++;
        size_t len = strlen(s);
        while (len && (s[len - 1] == 10 || s[len - 1] == 13 || s[len - 1] == ' ' || s[len - 1] == 9)) s[--len] = 0;
        if (!len || *s == '#' || !strchr(s, '=')) continue;
        char *eq = strchr(s, '=');
        *eq = 0;
        if (0) {   /* (ps5: every line of the console's own file is taken: Grapnel's env_line_allowed) */
            fprintf(stderr, "env: " HOS_NAME_PREFIX "_env.txt: %s left out (only the game's switches, and no paths, are taken from it)\n", s);
            continue;
        }
        int ours = 0;
        for (int i = 0; i < from_file_n && !ours; i++) ours = !strcmp(from_file[i], s);
        if (!ours && getenv(s)) {
            fprintf(stderr, "env: %s: %s left out (set in the environment, which goes first)\n",
                    other && *other ? "HOS_ENV_FILE" : HOS_NAME_PREFIX "_env.txt", s);
            continue;
        }
        if (!ours && from_file_n < (int)(sizeof from_file / sizeof *from_file) && strlen(s) < sizeof from_file[0])
            strcpy(from_file[from_file_n++], s);
#ifdef __PROSPERO__
        {   /* (lot 80) a file named under the data folder the game does not use is read under the one it does: the takeover brought
               a hookshot_env.txt that says RX_VK_SKIP_FILE=/data/hookshot/skip.txt along into /data/grapnel (and a file written
               for /data/grapnel works when /data/hookshot is used in place). host/posix/ps5_data_folder.h */
            char moved[MAX_PATH + 32];
            if (ps5_data_path_follow(eq + 1, hos_ps5_data_root(), moved, sizeof moved)) {
                hos_ps5_trail("env: %s: %s read as %s (the data folder is %s)", s, eq + 1, moved, hos_ps5_data_root());
                setenv(s, moved, 1);
                set++;
                continue;
            }
        }
#endif
#ifdef _WIN32
        *eq = '=';
        _putenv(s);
#else
        setenv(s, eq + 1, 1);
#endif
        set++;
    }
    fclose(f);
    return set;
}
#endif

float hos_aspect_ratio = 0;   /* (the window's default shape: host/display.c) */
float hos_screen_ratio = 0;   /* (the main screen's shape, width over height, set before the game's settings are read: 0 none) */
/* (the widescreen system mod, game/mods/widescreen) read by the widescreen hook sites in the game's code; 0: the game's own 16:9 */
volatile uint64_t hos_wide_out, hos_wide_scene;
volatile float hos_wide_ratio, hos_wide_squeeze, hos_wide_margin;
int hos_camera_trace_enabled(void) {
    FILE *marker = fopen("camera-clearance.trace", "rb");
    if (!marker) return 0;
    fclose(marker);
    return 1;
}
/* Swap can keep a small Linux PC from running out of backing storage without keeping it responsive.
   Warn below the existing 10 GiB floor in physical RAM there too; this is not a promise that 10 GiB is enough.
   The game starts anyway, and headless runs only log the warning. Windows keeps its commit-limit check. */
#define HOS_MEMORY_NEEDED_MB 10240ull
/* unified GPU memory: begin */
#if defined(__linux__) && !defined(_WIN32)
/* An AMD APU (a BC-250, a handheld) shares its RAM with the GPU: the BIOS keeps a part of it for the GPU (its "UMA frame
   buffer"), and Linux reports only the rest as RAM. That part is memory the board has, so it counts toward the floor; a
   discrete card's own memory is not system memory and never counts. The kernel says which card is an APU through the
   amdgpu render node's device-info query (Mesa's `is_apu`), and how much it keeps through sysfs. Anything that can't be
   read counts for nothing: the warning stays. The query is written out here (checked against libdrm's header in
   tests/test_low_memory_notice.py) so the build needs no libdrm. */
#ifndef HOS_DRM_SYSFS
#define HOS_DRM_SYSFS "/sys/class/drm"
#define HOS_DRM_DEV "/dev/dri"
#define HOS_DRM_IOCTL ioctl
#endif
struct hos_amdgpu_info { uint64_t return_pointer; uint32_t return_size, query; uint32_t unused[4]; };   /* (drm_amdgpu_info) */
#define HOS_AMDGPU_INFO_REQUEST _IOW('d', 0x40 + 0x05, struct hos_amdgpu_info)   /* (DRM_IOCTL_AMDGPU_INFO) */
#define HOS_AMDGPU_DEV_INFO_QUERY 0x16   /* (AMDGPU_INFO_DEV_INFO) */
#define HOS_AMDGPU_FLAGS_AT 136          /* (where drm_amdgpu_info_device's ids_flags is) */
#define HOS_AMDGPU_FUSION 1ull           /* (AMDGPU_IDS_FLAGS_FUSION: an APU) */
static int amd_apu_node(const char *node) {
    char path[320];
    snprintf(path, sizeof path, HOS_DRM_DEV "/%s", node);
    const int fd = open(path, O_RDWR | O_CLOEXEC);
    if (fd < 0) return 0;
    unsigned char info[HOS_AMDGPU_FLAGS_AT + 8] = {0};   /* (the kernel copies what fits) */
    struct hos_amdgpu_info request = {.return_pointer = (uintptr_t)info, .return_size = sizeof info, .query = HOS_AMDGPU_DEV_INFO_QUERY};
    const int ok = HOS_DRM_IOCTL(fd, HOS_AMDGPU_INFO_REQUEST, &request) == 0;
    close(fd);
    uint64_t flags;
    memcpy(&flags, info + HOS_AMDGPU_FLAGS_AT, sizeof flags);
    return ok && (flags & HOS_AMDGPU_FUSION);
}
static unsigned long long drm_file_number(const char *node, const char *file, int base) {
    char path[400], text[64] = "";
    snprintf(path, sizeof path, HOS_DRM_SYSFS "/%s/device/%s", node, file);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    if (!fgets(text, sizeof text, f)) text[0] = 0;
    fclose(f);
    return strtoull(text, NULL, base);
}
/* (MB: the largest the APUs keep, 0 when there is none) */
static unsigned long long shared_gpu_mb(void) {
    DIR *dir = opendir(HOS_DRM_SYSFS);
    if (!dir) return 0;
    unsigned long long best = 0;
    for (const struct dirent *e; (e = readdir(dir));) {
        if (strncmp(e->d_name, "renderD", 7) || drm_file_number(e->d_name, "vendor", 16) != 0x1002) continue;
        const unsigned long long mb = drm_file_number(e->d_name, "mem_info_vram_total", 10) >> 20;
        if (mb > best && amd_apu_node(e->d_name)) best = mb;
    }
    closedir(dir);
    return best;
}
#endif
/* unified GPU memory: end */
static int memory_notice_text(unsigned long long ram_mb, unsigned long long swap_mb, char *out, size_t cap) {
#if defined(__linux__) && !defined(_WIN32)
    if (ram_mb < HOS_MEMORY_NEEDED_MB) {
        snprintf(out, cap,
                 "This PC has %.1f GiB of RAM and %.1f GiB of swap. Longshot recommends 16 GB of RAM or more; "
                 "the game alone can use more than 13 GiB.\n\n"
                 "Swap can prevent an out-of-memory exit, but heavy swapping can make the game and desktop unresponsive. "
                 "Close other programs before playing. More swap is not a replacement for RAM. The game starts anyway.",
                 ram_mb / 1024.0, swap_mb / 1024.0);
        return 1;
    }
#endif
    if (ram_mb + swap_mb >= HOS_MEMORY_NEEDED_MB) return 0;
    snprintf(out, cap,
             "This PC has %.1f GB of memory and %.1f GB of swap (the page file on Windows). The game needs about %llu GB of the "
             "two together; with less it can close by itself while it loads.\n\nClose other programs, or add swap (on Windows: "
             "let it manage the page file's size), then start the game again. It starts now anyway.",
             ram_mb / 1024.0, swap_mb / 1024.0, HOS_MEMORY_NEEDED_MB / 1024);
    return 1;
}
#ifndef A64_MEM_ZERO
static void memory_notice(void) {
    unsigned long long ram = 0, swap = 0, gpu = 0;   /* (MB; gpu: what an APU keeps for itself, counted with the RAM) */
#ifdef _WIN32
    MEMORYSTATUSEX m = {.dwLength = sizeof m};
    if (!GlobalMemoryStatusEx(&m)) return;
    ram = m.ullTotalPhys >> 20;
    swap = m.ullTotalPageFile > m.ullTotalPhys ? (m.ullTotalPageFile - m.ullTotalPhys) >> 20 : 0;   /* (the commit limit: RAM and page file) */
#elif defined(__linux__)
    struct sysinfo si;
    if (sysinfo(&si)) return;
    ram = ((unsigned long long)si.totalram * si.mem_unit) >> 20, swap = ((unsigned long long)si.totalswap * si.mem_unit) >> 20;
    gpu = shared_gpu_mb();
#else
    return;
#endif
    char text[768], counted[96] = "";
    if (gpu) snprintf(counted, sizeof counted, ", %llu MB the GPU keeps for itself (counted)", gpu);
    if (!memory_notice_text(ram + gpu, swap, text, sizeof text)) {
        hos_log("boot: %llu MB of memory, %llu MB of swap%s", ram, swap, counted);
        return;
    }
#if defined(__linux__) && !defined(_WIN32)
    if (gpu) {
        const size_t used = strlen(text);
        snprintf(text + used, sizeof text - used, "\n\nThat counts the %.1f GiB the integrated GPU keeps for itself (the BIOS's video "
                 "memory setting) with the %.1f GiB of RAM Linux reports.", gpu / 1024.0, ram / 1024.0);
    }
    hos_log("boot: LOW MEMORY: %llu MB of memory, %llu MB of swap%s; below %llu MB of physical RAM: heavy swapping can make "
            "the game and desktop unresponsive (16 GB RAM or more recommended)", ram, swap, counted, HOS_MEMORY_NEEDED_MB);
#else
    hos_log("boot: LOW MEMORY: %llu MB of memory, %llu MB of swap, below the ~%llu MB the game needs", ram, swap, HOS_MEMORY_NEEDED_MB);
#endif
    if (env_on("HOS_HEADLESS")) return;
#ifndef _WIN32
    int hos_sdl_load(void);
    hos_sdl_load();   /* (host/posix MessageBoxA shows it through the SDL already loaded) */
#endif
    MessageBoxA(NULL, text, "Longshot", MB_OK | MB_ICONWARNING);
}
#endif
/* (longshot, linux) What driver_env_choose did with the driver's environment, said again in the game's own log once it is open
   (it runs before, when stderr is still the launcher's) */
static char driver_env_said[1024];
static void driver_env_log(void) {
    if (driver_env_said[0]) hos_log("%s", driver_env_said);
}
#ifdef _WIN32
/* (longshot) On laptops with two GPUs, the drivers run a program on the dedicated one when it exports these (NVIDIA Optimus, AMD
   PowerXpress): without them a laptop could put the game on its integrated GPU, 5 fps */
__declspec(dllexport) unsigned long NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;

/* (longshot) The game's paths are UTF-8 char strings through Windows' A functions and fopen: its manifest (builder/crates/build-compile/src/generated/res.rs)
   makes the process's code page UTF-8, from Windows 10 1903 on. Before that, or with the manifest missing, those take the system's
   ANSI code page, and a folder name it cannot spell (Japanese on a Western Windows, an emoji) comes back as "?": nothing opens and
   the game closed with no window and no log. The exe's own path through GetModuleFileNameA must name the exe (a name past HOS_PATH_CAP
   bytes fails the same way); when it does not, a message says why (none for the builder's --prepare-shaders run: its log has it). */
static int narrow_paths_ok(int argc, char **argv) {
    char a[HOS_PATH_CAP];
    const DWORD n = GetModuleFileNameA(NULL, a, HOS_PATH_CAP);
    wchar_t w[HOS_PATH_CAP] = L"";
    GetModuleFileNameW(NULL, w, HOS_PATH_CAP);
    /* (the code page not UTF-8 (the manifest's activeCodePage not applied: before Windows 10 1903, 1809 LTSC): the A
       functions take the ANSI code page's bytes, which the game's UTF-8 paths (hos_game_path_a) are only for plain ASCII.
       A path the ANSI code page spells (Zélda on a Western Windows) opened here but named nothing once made UTF-8) */
    int plain = 1;
    for (const wchar_t *c = w; *c; c++) plain &= *c < 0x80;
    if (n && n < HOS_PATH_CAP && GetFileAttributesA(a) != INVALID_FILE_ATTRIBUTES && (plain || GetACP() == CP_UTF8)) return 1;
    fprintf(stderr, "longshot: this folder's path cannot be opened (code page %u, %s): move the game to a folder with a plain name\n",
            GetACP(), n >= HOS_PATH_CAP ? "too long" : "has characters the code page lacks");
    int quiet = env_on("HOS_HEADLESS");
    quiet |= argc > 1 && !strcmp(argv[1], "--prepare-shaders");
    if (!quiet) {
        wchar_t text[HOS_PATH_CAP + 640];
        _snwprintf(text, sizeof text / sizeof text[0],
                   L"Longshot can't open its files in this folder:\n\n%ls\n\n"
                   L"%ls\n\nMove the game folder somewhere with a shorter name of plain letters and digits (for example C:\\Games\\Longshot), "
                   L"or update Windows.",
                   w, GetACP() == CP_UTF8 ? L"The path is too long."
                                          : L"Its name has characters this Windows can only give the game from Windows 10 version 1903 on.");
        text[sizeof text / sizeof text[0] - 1] = 0;
        MessageBoxW(NULL, text, L"Longshot", MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
    }
    return 0;
}

#endif

/* (longshot) The game process runs only as the builder's child: the builder (Longshot.exe, Longshot) is the game,
   and gives the process it starts its channel (host/builder_channel.h). Started any other way (a player opening the game
   folder's longshot-game, a script), it says so and ends with 1, before it starts anything: a message box on
   Windows, SDL's on Linux (none headless), and stderr. With the channel its hello is said at once, and a builder that
   refuses it or says no start (what it decided: the settings file, the sandbox's word; an older builder) ends the start
   too: the game never works those out itself (game/game.h game_builder_started). There is no other start, in an
   AppContainer or not. docs/dev/reference/build.md, "Only the builder starts the game" */
/* (Grapnel Shot Next) a PC run that makes the console driver's shader cache (scripts/grapnel-next/prepare_next.sh): the game's
   --prepare-shaders, first, with RX_VK_CONSOLE_PREPARE_RUN=1, on the PC model of the console's driver. No game runs and nothing
   of the player's: the shaders are prepared, then the run ends (rx_prepare_shaders), so it starts as the builder's own
   preparation would, without the builder */
static int console_cache_run(int argc, char **argv) {
    const char *e = getenv("RX_VK_CONSOLE_PREPARE_RUN");
    return argc > 1 && !strcmp(argv[1], "--prepare-shaders") && e && !strcmp(e, "1");
}

static int started_by_builder(void) {
#ifdef __PROSPERO__
    /* (Grapnel Shot Next) a title: the console's shell starts it, from the home screen, and no builder ever does; there is
       no channel to claim. What the builder would say has its defaults on the console: the saves in the data folder's user/
       (below, at the user folder), the settings at their defaults (host/options_path.c) */
    return 1;
#endif
    if (bc_claim() == 1) {
        if (game_builder_started()) return 1;
        fprintf(stderr, "longshot: the builder's channel could not be used (the line above says why): the game does not start\n");
        return 0;
    }
#ifdef _WIN32
    MessageBoxW(NULL,
                L"This is a part of Longshot that can't be started by itself.\n\n"
                L"Start Longshot with Longshot.exe, or from the Longshot Launcher.",
                L"Longshot", MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND);
#else
    {   /* (host/posix's MessageBoxA: stderr, and SDL's box when not headless) */
        const char *headless = getenv("HOS_HEADLESS");
        const char *text = "This is a part of Longshot that can't be started by itself.\n\n"
                           "Start Longshot with the Longshot program in its folder, or from the Longshot Launcher.";
        if (headless && headless[0] && strcmp(headless, "0")) fprintf(stderr, "Longshot: %s\n", text);
        else MessageBoxA(NULL, text, "Longshot", MB_OK);
    }
#endif
    return 0;
}

/* (longshot) `longshot-builder game --wait-for-debugger`: LONGSHOT_WAIT_FOR_DEBUGGER=1 and the game waits here, its first
   step after the builder's check, until a debugger is attached (the builder said its process id). Taken out of the
   environment, so what it starts again does not wait */
static void wait_for_debugger(void) {
    const char *v = getenv("LONGSHOT_WAIT_FOR_DEBUGGER");
    if (!v || strcmp(v, "1")) return;
#ifdef _WIN32
    _putenv_s("LONGSHOT_WAIT_FOR_DEBUGGER", "");
    while (!IsDebuggerPresent()) Sleep(50);
#else
    unsetenv("LONGSHOT_WAIT_FOR_DEBUGGER");
    for (;;) {
        char buf[4096];
        const int fd = open("/proc/self/status", O_RDONLY | O_CLOEXEC);
        const ssize_t n = fd >= 0 ? read(fd, buf, sizeof buf - 1) : -1;
        if (fd >= 0) close(fd);
        if (n <= 0) return;
        buf[n] = 0;
        const char *t = strstr(buf, "TracerPid:");
        if (!t) return;
        t += 10;
        while (*t == ' ' || *t == '\t') t++;
        if (*t != '0') return;
        usleep(50000);
    }
#endif
}

/* The game module's table, before anything reads the image's constants or calls the game (host/game_module.c); a
   module that is missing or does not fit ends the start with its sentence. The builder's --prepare-shaders run needs
   none: it returns before the image (a runtime on its own prepares the shaders too) */
static int game_module_first(int argc, char **argv) {
    char why[1024];
    if (hos_game_module_load(why, sizeof why)) return 1;
    for (int i = 1; i < argc; i++)
        if (i == 1 && !strcmp(argv[i], "--prepare-shaders")) return 1;
    fprintf(stderr, "longshot: %s\n", why);
    return 0;
}

#ifdef _WIN32
static void win_unset_env(const char *name) {
    SetEnvironmentVariableA(name, NULL);
    char buf[128];
    if (snprintf(buf, sizeof buf, "%s=", name) < (int)sizeof buf) _putenv(buf);
}
/* Disable Fossilize before Vulkan loads. Prefer the prepared cache over an empty Steam
   cache, but keep a populated Steam cache when it may be the only warm copy. */
static void win_steam_driver_env_choose(void) {
    const SteamShaderEnvPlan plan = steam_shader_env_classify(
        getenv("SteamAppId"),
        getenv("SteamGameId"),
        getenv("ENABLE_VK_LAYER_VALVE_steam_fossilize_1"),
        getenv("__GL_SHADER_DISK_CACHE_PATH"),
        getenv("__GL_SHADER_DISK_CACHE_APP_NAME"),
        getenv("__GL_SHADER_DISK_CACHE_READ_ONLY_APP_NAME"),
        getenv("__GL_SHADER_DISK_CACHE_READ_ONLY_APP_NAME_2"));
    const int keep_nv = steam_shader_env_has_nv_drops(&plan) && steam_shader_env_keep_nv(&plan);
    const int dropped_nv = steam_shader_env_has_nv_drops(&plan) && !keep_nv;
    if (!plan.drop_fossilize && !dropped_nv && !keep_nv) return;
    if (plan.drop_fossilize) {
        SetEnvironmentVariableA("DISABLE_VK_LAYER_VALVE_steam_fossilize_1", "1");
        _putenv("DISABLE_VK_LAYER_VALVE_steam_fossilize_1=1");
        win_unset_env("ENABLE_VK_LAYER_VALVE_steam_fossilize_1");
    }
    if (dropped_nv && plan.drop_nv_path) win_unset_env("__GL_SHADER_DISK_CACHE_PATH");
    if (dropped_nv && plan.drop_nv_app_name) win_unset_env("__GL_SHADER_DISK_CACHE_APP_NAME");
    if (dropped_nv && plan.drop_nv_ro_app_name) win_unset_env("__GL_SHADER_DISK_CACHE_READ_ONLY_APP_NAME");
    if (dropped_nv && plan.drop_nv_ro_app_name_2) win_unset_env("__GL_SHADER_DISK_CACHE_READ_ONLY_APP_NAME_2");
    if (plan.drop_fossilize && dropped_nv) {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: Steam Fossilize layer disabled and Steam NVIDIA shader cache overrides dropped so NVIDIA reuses the prepared GLCache");
    } else if (plan.drop_fossilize && keep_nv) {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: Steam Fossilize layer disabled; NVIDIA cache overrides kept to preserve the Steam cache");
    } else if (plan.drop_fossilize) {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: Steam Fossilize layer disabled (DISABLE_VK_LAYER_VALVE_steam_fossilize_1=1)");
    } else if (dropped_nv) {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: Steam NVIDIA shader cache overrides dropped so NVIDIA reuses the prepared GLCache");
    } else {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: Steam NVIDIA cache overrides kept to preserve the Steam cache");
    }
    fprintf(stderr, "%s\n", driver_env_said);
}
#endif

#ifdef _WIN32
int main(int argc, char **argv) {
#else
static int game_main(int argc, char **argv) {
#endif
#ifdef _WIN32   /* (the Windows start; Linux's main below does its own) */
    hos_start_mark("main");   /* (the executable and its libraries loaded: host/start_timeline.h) */
    {   /* (longshot) --version, --help and `longshot mod` (which points at the builder's mod tools): game/game.h
           game_mod_tool, in Rust: first, so it starts nothing of the game. -1: not the tools' command line, the game starts */
        const int tool = game_mod_tool(argc, argv);
        if (tool >= 0) return tool;
    }
    if (!game_module_first(argc, argv)) return 1;
#ifdef TRACY_ENABLE
    hos_tracy_start();   /* (LONGSHOT_TRACY: the profiler's client, in the game alone: host/hos_tracy.h) */
#endif
    if (!narrow_paths_ok(argc, argv)) return 1;
    if (!console_cache_run(argc, argv) && !started_by_builder()) return 1;   /* (and the builder's channel ends kept from what the game starts) */
    wait_for_debugger();
    hos_start_mark("channel");
    hos_game_layout();   /* (the game folder's cache/ and logs/, before anything writes there: longshot-game's layout.rs) */
    hos_profiling_env();   /* (HOS_PROFILE=1, host/profiling.c: the environment the builder gave, its file's lines in it) */
    win_steam_driver_env_choose();
    /* (longshot) the game's test mode's switches (--mod-tests <folder>, or HOS_MOD_TESTS) and --mod-dev, before the
       options file, the sandbox and the mods are looked at (game/game.h game_start_args): -1 goes on, else the run did not
       start and this is its exit code. Inside the sandbox's container it runs after hos_sandbox_start below: the test mode
       reads the folder it is given (its mod.toml, or the mods in it), which the container reaches only through the
       builder's file layer, and a start before it set LONGSHOT_DEV_MODS empty */
    if (!hos_sandbox_in_container()) {
        const int code = game_start_args(argc, argv);
        if (code >= 0) return code;
    }
#endif
    /* (the settings file the builder chose, from its hello: taken before the renderer reads it; Linux's main took it
       already: host/options_path.c) */
    hos_options_choose();
#ifdef _WIN32
    // doc: docs/dev/reference/sandbox.md#windows
    /* (longshot) the process sandbox (host/sandbox_windows.c): before the log is moved, anything starts a thread or SDL,
       Vulkan or the image are loaded, and after the settings file is chosen. Inside the container it connects to the
       builder's pipes (0); outside one, a game the builder did not confine ends the start here (-1). Not for the
       builder's preparation, which runs no game; HOS_SANDBOX=0 turns it off (the builder works the plan out itself:
       build_core::sandbox_windows::plan) */
    {
        user_dir_early();              /* (the user folder: the builder's choice, its hello's) */
        (void)hos_save_dir_choose();   /* (the save folder: the builder's, its hello's; game_main refuses a refused one) */
        const int sandbox = hos_sandbox_start(argc, argv);
        if (sandbox < 0) return 1;
        if (hos_sandbox_in_container()) {   /* (the test mode's start, its folder reached through the file layer now) */
            const int code = game_start_args(argc, argv);
            if (code >= 0) return code;
        }
    }
    {   // (the whole process, not only the window's thread: the renderer asks the window's size from its own, and on a 4K screen at 150%
        // Windows answered such a thread 2560 x 1440: the picture was that size, in the corner of the window. Longshot issues 15, 18, 20)
        typedef BOOL(WINAPI * SetAware)(void *);
        SetAware set = (SetAware)(void *)GetProcAddress(GetModuleHandleA("user32.dll"), "SetProcessDpiAwarenessContext");
        if (set && !env_on("HOS_DPI_UNAWARE")) set((void *)(intptr_t)-4);
    }
#endif
#ifdef __PROSPERO__
    void hos_crash_record_prepare(const char *log_path);
    {   // (started from its icon the game has nowhere to log to: longshot_log.txt in the game folder's logs/ (host/game_layout.c), for players to send in)
#ifdef _WIN32
        {   /* (started again by the Insert menu's Restart now (host/hos_relaunch.c): the run before still has its log open until
               it exits, so wait for it (up to 10 s) before the log moves to .1, or the move fails and its log is overwritten) */
            const char *of = getenv("HOS_RESTART_OF");
            if (of && *of) {
                HANDLE before = OpenProcess(SYNCHRONIZE, FALSE, (DWORD)strtoul(of, NULL, 10));
                if (before) WaitForSingleObject(before, 10000), CloseHandle(before);
                SetEnvironmentVariableA("HOS_RESTART_OF", NULL);   /* (not passed on: a later restart sets its own) */
                _putenv("HOS_RESTART_OF=");
            }
        }
#endif
        HANDLE err = GetStdHandle(STD_ERROR_HANDLE);
        if (!err || err == INVALID_HANDLE_VALUE || GetFileType(err) == FILE_TYPE_UNKNOWN) {
            char path[MAX_PATH + 32];
            DWORD n = hos_game_path_a(path, MAX_PATH);
            while (n && path[n - 1] != 92 && path[n - 1] != 47) n--;
#ifndef __PROSPERO__   /* (ps5: beside the game, as the console's log has always been: no logs/ there) */
            if (n && n + 5 < MAX_PATH) {   /* (its logs/, which hos_game_layout made; else beside the game, as before) */
                memcpy(path + n, "logs", 5);
                if (GetFileAttributesA(path) != INVALID_FILE_ATTRIBUTES) path[n + 4] = path[n - 1], n += 5;
            }
#endif
            memcpy(path + n, HOS_NAME_PREFIX "_log.txt", 17);
            hos_crash_record_prepare(path);   /* recovery before rotation; keep this run's actual destination */
            /* (the four runs before stay as longshot_log.1.txt (the last) to .4.txt: a player who started the game again after a
               crash sent in the new run's log, and the crash was gone) */
            char from[MAX_PATH + 32], to[MAX_PATH + 32];
            for (int k = 4; k >= 1; k--) {
                if (k == 1) memcpy(from + n, HOS_NAME_PREFIX "_log.txt", 17), memcpy(from, path, n);
                else memcpy(from, path, n), snprintf(from + n, 32, HOS_NAME_PREFIX "_log.%d.txt", k - 1);
                memcpy(to, path, n), snprintf(to + n, 32, HOS_NAME_PREFIX "_log.%d.txt", k);
                MoveFileExA(from, to, MOVEFILE_REPLACE_EXISTING);
            }
#ifdef __PROSPERO__
            /* (ps5) standard error is klog's pipe (hos_ps5_start), which a freopen would end: hos_log writes the file beside
               the game as on a PC (host/hos_thread.c), and klog gets its lines only with HOOKSHOT_PS5_KLOG=1: it is slow */
            extern FILE *hos_log_tee;
            extern int hos_log_klog;
            hos_log_klog = env_on("HOOKSHOT_PS5_KLOG");
            if ((hos_log_tee = fopen(path, "w"))) setvbuf(hos_log_tee, NULL, _IONBF, 0), chmod(path, 0666);
            extern char hos_log_tee_path[];
            if (hos_log_tee) snprintf(hos_log_tee_path, 1024, "%s", path);   /* (the log thread's block goes through the broker) */
            fprintf(stderr, "ps5: the log: %s%s\n", path, hos_log_tee ? "" : ": NOT OPENED (klog only)");
            HOS_TRAIL("game: the log %s: %s", path, hos_log_tee ? "open" : "NOT OPENED (klog only)");
#else
#if !defined(_WIN32) && !defined(A64_MEM_ZERO)
            startup_stderr = fcntl(STDERR_FILENO, F_DUPFD_CLOEXEC, 0);
#endif
            /* (opened first: freopen closes stderr when it cannot open the file, and the next file opened would take its
               descriptor. A log that cannot be written leaves the stderr the game was started with) */
            FILE *log = fopen(path, "w");
            if (log) {
                fclose(log);
                if (freopen(path, "w", stderr)) setvbuf(stderr, NULL, _IONBF, 0);
            }
#endif
        } else hos_crash_record_prepare(NULL);   /* an externally supplied stderr, not the game's log */
    }
    hos_log(HOS_NAME_PREFIX " %s", LONGSHOT_VERSION);   /* (the log's first line: which build a report comes from) */
#else
    /* (the game's log is the builder's: it turned the runs before over, made longshot_log.txt and copies everything this
       process writes to its stderr into it, redacted, and to the stderr the builder was given (build_core::game_log), so
       the game opens, moves and names no file of its logs folder. Its crash record is the builder's too: the block it
       handed the game, host/hos_crash_record.h; none in a --prepare-shaders run) */
    void hos_crash_record_start(const char *version);
    hos_crash_record_start(LONGSHOT_VERSION);
    hos_log("longshot %s", LONGSHOT_VERSION);   /* (the log's first line: which build a report comes from) */
#endif
    const char *hos_report_run_id(void);
    hos_log("run_id: %s", hos_report_run_id());
    hos_log_flush();   /* (the run's own boundary, on disk before anything written straight to stderr: on Windows
                          hos_log batches up to 250 ms, and a fast start that fails right after (no image, a guest
                          window that can't be reserved, an image that can't be opened) writes its line direct —
                          physically before the queued banner, so the crash dialog's reader gated at the run's
                          run_id would never see the failure it is there to explain. The flush costs one write at
                          start, and the report keeps both the version and the startup-failure line (issue #1374,
                          review round three)) */
    hos_game_layout_log();
    driver_env_log();
#ifndef __EMSCRIPTEN__
    {   /* (longshot) what the process sandbox did before the log was open (host/sandbox_linux.c, host/sandbox_windows.c), and
           the game side told whether this run is confined: a player's script mod starts only when files and the network both
           are, and on Linux the local services too (Landlock ABI 9, or below it the private folders: host/sandbox.h
           hos_sandbox_lets_scripts, hos_sandbox_held_why for why not; game/game.h game_set_confined; HOS_SANDBOX=0, the
           player's own choice, lets them start unconfined) */
        hos_sandbox_log();
        game_set_confined(hos_sandbox_lets_scripts());
        game_set_held_why(hos_sandbox_held_why());
        game_set_sandbox_note(hos_sandbox_note());
    }
#endif
    void hos_control_start(const char *version);
    hos_control_start(LONGSHOT_VERSION);   /* (HOS_CONTROL=<socket>: the control bridge, host/control.c) */
    const char *image = NULL;
    /* (longshot) --compile-shaders all or most: what a preparation of this run builds (gpu/vk/vk_draw.cpp compile_all), over
       compile_shaders= in longshot_options.ini; as RX_VK_COMPILE_SHADERS, set before --prepare-shaders runs, wherever it stands */
    for (int i = 1; i + 1 < argc; i++)
        if (!strcmp(argv[i], "--compile-shaders")) {
#ifdef _WIN32
            char set[64];
            snprintf(set, sizeof set, "RX_VK_COMPILE_SHADERS=%s", argv[i + 1]);
            _putenv(set);
#else
            setenv("RX_VK_COMPILE_SHADERS", argv[i + 1], 1);
#endif
        }
    hos_prepare_args_env(argc, argv);   /* (longshot) a supervised preparation's journal, skips and limit: prepare_args.h */
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--romfs") && i + 1 < argc) hos_romfs_dir = argv[++i];
        else if (!strcmp(argv[i], "--compile-shaders") && i + 1 < argc) i++;   /* (taken above) */
        else if (hos_prepare_arg_switch(argv[i]) && i + 1 < argc) i++;         /* (taken above) */
        else if (!strcmp(argv[i], "--user") && i + 1 < argc) i++;   /* (the builder's choice: user_dir_early) */
        else if (!strcmp(argv[i], "--trace")) hos_trace = 1;
        /* (longshot) a build's last step: no game. Only as the first argument, as the builder starts it
           (build_core::sandbox_linux prepare_run): anywhere else it starts no unconfined run */
        else if (i == 1 && !strcmp(argv[i], "--prepare-shaders")) {
#ifdef _WIN32
            _putenv("LONGSHOT_PREPARE_ONLY=1");
#else
            setenv("LONGSHOT_PREPARE_ONLY", "1", 1);
#endif
            int rx_prepare_shaders(void);
            if (rx_prepare_shaders()) {
                printf("@@done shaders\n");
                return 0;
            }
            printf("@@error no usable Vulkan here: the game prepares its shaders at its first start\n");
            return 3;
        }
        else if (hos_settings_arg(argv[i]) == 2 && i + 1 < argc) i++;   /* (the game's settings for the run: modtool.rs) */
        else if (hos_settings_arg(argv[i])) {}
        else if (hos_mod_arg(argv[i]) == 2 && i + 1 < argc) i++;   /* (taken by game_start_args) */
        else if (hos_mod_arg(argv[i])) {}
        else if (!image) image = argv[i];
    }
    static char beside_image[HOS_PATH_CAP], beside_romfs[HOS_PATH_CAP];
    if (!image) {   /* (longshot) started with nothing, as a game is: everything beside the executable (the builder's folder) */
        char dir[HOS_PATH_CAP];
        const DWORD len = hos_game_path_a(dir, HOS_PATH_CAP);
        char *slash = len ? strrchr(dir, SEP) : NULL;
        if (slash) {
            *slash = 0;
            SetCurrentDirectoryA(dir);
            snprintf(beside_image, HOS_PATH_CAP, "%s" SEP_S "%s", dir, hos_organized_build() ? "data/image.bin" : "image.bin");
            snprintf(beside_romfs, HOS_PATH_CAP, "%s" SEP_S "romfs", dir);
            if (GetFileAttributesA(beside_image) != INVALID_FILE_ATTRIBUTES) {
                image = beside_image;
                if (!hos_romfs_dir) hos_romfs_dir = beside_romfs;
            }
        }
    }
    if (!image) {
        fprintf(stderr, "usage: %s [image.bin] [--romfs <dir>] [--user <dir>] [--trace] [--prepare-shaders] [--compile-shaders all|most]\n",
                argv[0]);
        return 2;
    }
    {   /* (longshot) The RomFS read in place from the player's .nup (romfs_index.h): the game folder has the index the
           builder wrote beside image.bin, and no romfs folder. A .nup moved or replaced is said here, before the game starts */
        static char index_path[2048], romfs_beside[2048];
        if (!hos_romfs_index_beside(image, index_path, sizeof index_path))
            hos_fatal(NULL, "romfs_index_bad: the game folder's path is too long (%s)", image);
        /* (started as `game image.bin` with no --romfs: the romfs folder beside the image, as a start with nothing has it
           beside the executable, so the index beside the image is opened when that folder is not there) */
        if (!hos_romfs_dir && hos_romfs_dir_beside(image, romfs_beside, sizeof romfs_beside)) hos_romfs_dir = romfs_beside;
        if (hos_romfs_dir && GetFileAttributesA(hos_romfs_dir) == INVALID_FILE_ATTRIBUTES &&
            GetFileAttributesA(index_path) != INVALID_FILE_ATTRIBUTES) {
            extern HosRomfsIndex *hos_romfs_index;   /* nn_fs.c */
            char why[1536];
            hos_romfs_index = hos_romfs_index_open(index_path, why, sizeof why);
            if (!hos_romfs_index) hos_fatal(NULL, "%s", why);
            hos_log("romfs: %u files read in place from %s", hos_romfs_index_count(hos_romfs_index), hos_romfs_index_nup(hos_romfs_index));
        }
    }
    if (env_on("HOS_TRACE")) hos_trace = 1;
    if (env_on("HOS_HLE_STATS")) {
        void hos_hle_stats_start(void);
        hos_hle_stats_start();
    }
#ifdef __PROSPERO__
    if (!hos_user_dir) {   /* (Grapnel Shot Next: the data folder's user/, /data/grapnel-next/user: the working folder is the
                              title's /app0, which a title cannot write) */
        static char data_user[HOS_PATH_CAP];
        snprintf(data_user, sizeof data_user, "%s/user", hos_ps5_data_root());
        hos_user_dir = data_user;
    }
#endif
    if (!hos_user_dir) hos_user_dir = "user";   /* (no folder said: a start that keeps no saves) */
    /* (longshot) The run's save folder: the builder's choice, said in its hello (the profile's saves/, made and tried:
       build_core::user_folder saves_of). One it refused is a plain fatal error, never a fall back to the user folder's
       saves, which may be another profile's */
    if (!hos_save_dir_choose()) {
        hos_log("fatal: the save folder can't be used: %s", hos_save_dir_refused());
        fprintf(stderr, "longshot: the save folder can't be used: %s\n", hos_save_dir_refused());
        hos_log_flush();
        return 1;
    }
    if (hos_save_dir_chosen()) hos_log("fs: the saves are kept in %s (%s)", hos_save_dir_chosen(), hos_save_dir_source());
    recover_writes();   /* (what a write of a setting that a kill cut left: before anything reads the settings) */
    CreateDirectoryA(hos_user_dir, NULL);
    hos_options_log();   /* (the settings file the builder chose: host/options_path.c) */
    hos_start_mark("settings");
    if (!reserve_guest()) {
        fprintf(stderr, "cannot reserve the guest window\n");
        return 1;
    }
    hos_start_mark("reserve");
    void hos_crash_test_arm(void);
    hos_crash_test_arm();   /* (HOS_CRASH_TEST: a crash on purpose, once the crash handlers are set up: host/hos_crash_test.c) */
#ifdef A64_MEM_ZERO
    web_fs_init(NULL, hos_romfs_dir);
    /* (the whole file, no range: the server sends it brotli-compressed, 85 -> 26 MB) */
    const int got = web_fetch_all(image, A64_MEM + IMAGE_BASE, GUEST_SPACE - IMAGE_BASE);
    if (got < 0) {
        fprintf(stderr, "cannot fetch %s\n", image);
        return 1;
    }
    size_t n = (size_t)got;
#else
    FILE *f = fopen(image, "rb");
    if (!f) {
        fprintf(stderr, "cannot open %s\n", image);
        return 1;
    }
    /* exactly the file's size: a read into "the rest of the guest window" (~4 GB) made Windows commit physical memory
       for ~2 GB of it before the game ran (the whole heap was resident from the start, ~1.3 GB of it never used) */
    fseek(f, 0, SEEK_END);
    const long long file_size = _ftelli64(f);
    fseek(f, 0, SEEK_SET);
#ifdef __PROSPERO__
    HOS_TRAIL("game: image.bin: %lld bytes; the first guest commit: %lld MiB at %#llx", file_size, file_size >> 20,
              (unsigned long long)(uintptr_t)(A64_MEM + IMAGE_BASE));
    double trail_t = trail_ms();
#endif
    if (file_size > 0) hos_commit(IMAGE_BASE, (uint64_t)file_size);
#ifdef __PROSPERO__
    HOS_TRAIL_MEM("game: image.bin: guest memory committed in %.1f ms; reading it", trail_ms() - trail_t);
    trail_t = trail_ms();
#endif
    size_t n = 0;
#ifdef __linux__
    /* (linux, the window a memfd's) the kernel copies the image straight into the window's own pages (sendfile into
       the memfd at the image's offset), not a read through the mapping: no page fault for each of its pages, no copy
       through this process. It is not mapped from the file instead: the renderer hands the GPU the memfd's pages as
       dma-bufs, so the image must be in them. A copy cut short is read again as below */
    if (hos_guest_memfd >= 0 && file_size > 0 && (uint64_t)file_size <= GUEST_SPACE - IMAGE_BASE &&
        lseek(hos_guest_memfd, (off_t)IMAGE_BASE, SEEK_SET) == (off_t)IMAGE_BASE) {
        off_t in = 0;
        while (n < (size_t)file_size) {
            const ssize_t k = sendfile(hos_guest_memfd, fileno(f), &in, (size_t)file_size - n);
            if (k <= 0) break;
            n += (size_t)k;
        }
        if (n != (size_t)file_size) n = 0;
    }
#endif
    if (!n)
        n = file_size > 0 && (uint64_t)file_size <= GUEST_SPACE - IMAGE_BASE
                ? fread(A64_MEM + IMAGE_BASE, 1, (size_t)file_size, f) : 0;
    fclose(f);
#ifdef __PROSPERO__
    HOS_TRAIL("game: image.bin: %zu bytes read into the window in %.1f ms", n, trail_ms() - trail_t);
#endif
#endif
    if (IMAGE_BASE + n != hos_image_end) {
        fprintf(stderr, "%s: %zu bytes, the lifted code expects %#llx: lift and image do not match\n", image, n,
                (unsigned long long)(hos_image_end - IMAGE_BASE));
        return 1;
    }
    hos_start_mark("image");
    hos_mem_init(hos_image_end);
    {   /* (longshot) Widescreen and ultrawide (the widescreen system mod): HOS_ASPECT=<ratio> (2.3889 for 3440x1440), else the Insert menu's
           Aspect ratio (on unless it says 0) takes the main monitor's shape. The game's picture takes that shape at its own height (the
           world wider at the sides on an ultrawide screen, narrower on a 16:10 or 4:3 one), its 16:9 cameras the picture's ratio.
           An output that is not 16:9 takes precedence over both HOS_ASPECT and the Aspect ratio, matching the menu's picture. Wider
           than 16:9 the HUD, menus and movies keep the middle 16:9; narrower they fill the picture's width. Until now the one 16:9
           constant in the game's data was changed and the 16:9 picture stretched to the window. */
        const char *e = getenv("HOS_ASPECT");
        float want = e ? (float)atof(e) : 0.0f;
        if (!e) {
            void hos_monitor_prepare(void);
            int hos_monitor_screen_size(int *,int *);
            int hos_monitor_main_size(int *,int *);
            hos_monitor_prepare();   /* (the monitors, without the settings) */
            int sw=0,sh=0;
            /* (the screen's shape before the game's settings are read: an older file's 16:9 on a screen narrower than 16:9
               moves to the monitor's shape there, longshot-game options_store.rs migrate's version 6. The current or main
               monitor's, since the saved fullscreen monitor is itself a setting) */
            if (!hos_monitor_main_size(&sw,&sh)) {
                sw=GetSystemMetrics(SM_CXSCREEN); sh=GetSystemMetrics(SM_CYSCREEN);
            }
            if (hos_screen_ratio <= 0.0f) hos_screen_ratio = sh > 0 ? (float)sw / (float)sh : 0.0f;   /* (Linux: set by the SDL init) */
            /* (then the settings: the saved fullscreen monitor's size, when it is the one the run starts on) */
            if (!hos_monitor_screen_size(&sw,&sh)) {
                sw=GetSystemMetrics(SM_CXSCREEN); sh=GetSystemMetrics(SM_CYSCREEN);
            }
            /* (the Aspect ratio as the run started with it: the monitor's shape unless it says the game's 16:9) */
            const int on = HOS_SETTING_START(ultrawide, 1) != 0;
            if (on && sh > 0) want = (float)sw / (float)sh;
        }
        extern volatile uint64_t hos_wide_out, hos_wide_scene;
        extern volatile float hos_wide_ratio, hos_wide_squeeze, hos_wide_margin;
        uint32_t hos_output_size(int height);
        /* The picture for that shape (game/game.h game_wide_picture, the widescreen system mod's: an output of a shape of its
           own, the Insert menu's Aspect ratio of 21:9, 16:10, 4:3 or a 32:9 surround, asks for that shape over HOS_ASPECT and
           Ultrawide; a screen narrower than 16:9 keeps the game's height and is narrower; at most HOS_WIDE_MAX_PX pixels, as
           host/hos_wide_size.h's, which the Insert menu's Output and Render resolution rows share). The host keeps its words
           for the swapchain's size and the renderer (nn_applet.c, rx_backend.c); the game side logs it */
        GameWidePicture picture;
        if (game_wide_picture(want, hos_output_size(0), hos_output_size(1), &picture)) {
            hos_wide_out = (uint64_t)picture.out_h << 32 | picture.out_w;
            hos_wide_scene = (uint64_t)picture.scene_h << 32 | picture.scene_w;
            hos_wide_ratio = picture.ratio;
            hos_wide_squeeze = picture.squeeze;
            hos_wide_margin = picture.margin;
            hos_aspect_ratio = hos_wide_ratio;
        }
    }
    hos_log("boot: image %zu MB at %#llx, %llu MB of memory for the game", n >> 20, IMAGE_BASE,
            (unsigned long long)(hos_total_memory >> 20));
    if (hos_game_module_path()) hos_log("boot: the game module %s", hos_game_module_path());
#ifndef A64_MEM_ZERO
    memory_notice();
#endif
    /* (longshot) the game side (game/game.h, liblongshot_rs.a): the core's engine sites installed, the mods found (the
       profile's mods and profile.json, the system mods: the loader's scan) and their RomFS files published, and the mod runtime's
       step added to the acquire phase (it starts the mods at its first run). After the RomFS index, before the guest's
       first instruction */
    hos_start_mark("host");
    game_init();
    hos_start_mark("game_init");

    const A64Image *im = hos_game_image();   /* (the image's boot constants: gen/image.c, through the module's table) */
    Ctx *c = hos_boot_main_thread(im->main_stack_size);
    uint64_t sp = c->x[31];
    HOS_TRAIL("game: the guest main thread made (%llu KiB of stack)", (unsigned long long)(im->main_stack_size >> 10));
#ifdef __PROSPERO__
    {   /* (the scheduling report, every 10 s: "sched:" lines in the log, one in three in the trail; host/hos_thread.c) */
        void hos_sched_watch_start(void);
        hos_sched_watch_start();
    }
#endif
    void hos_prof_start(void);
    hos_prof_start();   /* HOS_PROFILE_EVERY=<seconds>, the samplers, HOS_PROFILE=1 */
    void hos_code_warm_start(void);
    hos_code_warm_start();   /* (longshot) the game's code kept in memory under pressure, HOS_CODE_WARM (host/code_warm.c) */
    void hos_chain_start(void);
    hos_chain_start();  /* HOS_CHAIN=<path> */
    hos_ab_start();     /* (longshot) HOS_AB=<switch>=<value>: an A/B within the run (host/hos_ab.c), before the game's threads */
#ifdef _WIN32
    timeBeginPeriod(1);   /* 1 ms timer resolution: the 60 Hz vsync and the game's frame pacing sleep in short steps */
    no_power_throttling();
    ws_floor();   /* (the game's memory kept in RAM under memory pressure: host/ws_floor.h) */
#endif
    void hos_display_start(void);
#ifdef __PROSPERO__
    HOS_TRAIL_MEM("game: renderer: starting (hos_display_start: Vulkan on the TV, the caches, the precompile)");
    const double trail_r = trail_ms();
#endif
    hos_display_start();  /* the game's window; HOS_HEADLESS=1 for none */
#ifndef __PROSPERO__
    {   /* (Grapnel Shot Next) the start menu on a PC (HOOKSHOT_PS5_LAUNCHER=1, to try the console's): there the renderer starts beside
           the game, which would ask who plays before the menu says. Its first instruction waits, as on the console */
        void hos_renderer_wait(void);
        const char *menu = getenv("HOOKSHOT_PS5_LAUNCHER");
        if (menu && !strcmp(menu, "1")) hos_renderer_wait();
    }
#endif
    hos_start_mark("display");
#ifdef __PROSPERO__
    {
        const char *rx_describe(void);
        const char *what = rx_describe();
        HOS_TRAIL_MEM("game: renderer: hos_display_start returned in %.0f ms: %s", trail_ms() - trail_r, what ? what : "?");
    }
    HOS_TRAIL("game: the first guest instruction is next (_init_libc0)");
#endif
    /* nn::init::Start's order (sdk+0xfa060), with rtld's three callbacks done here: f1 only marks rtld initialized,
       f2 is every module's DT_INIT, f3 the DT_FINIs (not needed: we never return from nnMain to unload). */
    call_guest(c, im->entry_init_libc0, sp, "_init_libc0");
    hos_start_mark("libc0");
    c->x[0] = hos_thread_handle(hos_self());   /* the main thread's handle */
    c->x[1] = 0;                               /* program arguments: none (an unmapped address) */
    call_guest_args(c, im->entry_nnosInitialize, sp, "nnosInitialize");
    hos_start_mark("nnos");
    void hos_thread_adopt_guest(HosThread *t);
    hos_thread_adopt_guest(hos_self());
    call_guest(c, im->entry_init_libc1, sp, "_init_libc1");
    hos_start_mark("libc1");
    /* nninitInitializeSdkModule (sdk+0xfa000) only opens the SDK's service clients (sm:, diag, oe, aoc, err, fs,
       pctl) over IPC; the HLE stands in for every one of them, so it is not run. */
    call_guest(c, im->entry_nninitStartup, sp, "nninitStartup");
    hos_start_mark("nninit");
    call_guest(c, im->entry_init_libc2, sp, "_init_libc2");
    hos_start_mark("libc2");
    for (int i = 0; i < im->module_count; i++) {
        char what[64];
        snprintf(what, sizeof what, "%s DT_INIT", im->module_name[i]);
        call_guest(c, im->module_init[i], sp, what);
    }
    hos_start_mark("module_init");   /* (nnMain entered next) */
    call_guest(c, im->entry_nnMain, sp, "nnMain");
    /* (longshot) the game is over: RenHDrum's backends stop and let go of the pads (host/rumble_renhdrum.c) */
    void hos_sdl_vibration_shutdown(void);
    hos_sdl_vibration_shutdown();
    hos_log("nnMain returned");
    void hos_pad_speaker_shutdown(void);   /* (longshot) host/pad_speaker.c */
    hos_pad_speaker_shutdown();
    void hos_crash_clean_end(void);
    hos_crash_clean_end();
    return 0;
}

#ifndef _WIN32
/* (linux) The window belongs on the process's main thread (SDL), so the game runs on a thread of its own, with the
   stack the guest main thread's lifted code needs (the main thread has the system's 8 MB): host/posix/display_sdl.c */
static int game_argc;
static char **game_argv;
static DWORD WINAPI game_thread(void *p) {
    (void)p;
    const UINT result = (UINT)game_main(game_argc, game_argv);
    void hos_crash_clean_end(void);
    hos_crash_clean_end();
    ExitProcess(result);
}
/* (longshot, linux) Room in the drivers' own shader caches for what the preparation builds. The pipelines the notes predict (~43,000
   in the game, vk_draw.cpp predict_run) are built into the driver's disk cache alone, not into longshot_vk_pipelines.bin, which is read in whole
   at every start. NVIDIA's cache holds 1 GiB by default and cleans itself down to that as it is written: a full preparation filled
   it to the limit (1026 MB) and the pipelines it dropped were compiled again in play. Mesa's (RADV, ANV) has the same 1 GiB default.
   Raised for this process only, before anything loads Vulkan; a value the player set (in the environment, or longshot_env.txt through the builder) is kept. Windows: the
   NVIDIA driver takes its size from the control panel's Shader Cache Size alone (no environment variable), for every program;
   the launcher raises it through NVIDIA's driver settings (LongshotLauncher's DriverSettings.RaiseShaderCache), and the game
   reads it for the log and the pipeline cache file's rule (gpu/vk/nvidia_cache_limit.h) */
static void driver_cache_room(void) {
    setenv("__GL_SHADER_DISK_CACHE_SIZE", "10737418240", 0);   /* (10 GiB, bytes) */
    setenv("MESA_SHADER_CACHE_MAX_SIZE", "10G", 0);
}
#include <errno.h>
#include <sys/stat.h>
/* (longshot, linux) NVIDIA's driver keeps no shader cache at all when __GL_SHADER_DISK_CACHE_PATH names a folder that does not exist:
   it neither creates it nor falls back to ~/.cache/nvidia, and every start compiles every pipeline again (a test of 300 pipelines:
   7.9 ms each at the first start and at the second, against 0.06 ms from the cache; driver 620.70). The folder a player or a
   launcher named is made here, before anything loads Vulkan. Mesa makes its own (MESA_SHADER_CACHE_DIR, parents too). Not needed:
   NVIDIA files the cache by the program's file name alone (bin/longshot), not its folder, bytes or date, nor VkApplicationInfo, so
   an update in place, a folder moved or copied and every Longshot folder on the PC share one cache (a cache of another driver or
   GPU is the driver's to drop) */
static void driver_cache_folder(void) {
    const char *dir = getenv("__GL_SHADER_DISK_CACHE_PATH");
    if (!dir || !*dir || strlen(dir) >= 4096) return;
    char path[4096];
    strcpy(path, dir);
    for (char *p = path + 1;; p++) {   /* (each parent, then the folder itself: mkdir -p) */
        const char c = *p;
        if (c != '/' && c) continue;
        *p = 0;
        if (mkdir(path, 0700) != 0 && errno != EEXIST) {
            fprintf(stderr, "vk: __GL_SHADER_DISK_CACHE_PATH %s: cannot make %s (%s): NVIDIA's driver keeps no shader cache\n", dir,
                    path, strerror(errno));
            return;
        }
        if (!c) {   /* (a file already at that name counts as made for mkdir, but the driver can't use it) */
            struct stat st;
            if (stat(path, &st) != 0 || !S_ISDIR(st.st_mode))
                fprintf(stderr, "vk: __GL_SHADER_DISK_CACHE_PATH %s: cannot make it, a file has that name: NVIDIA's driver keeps no shader cache\n", dir);
            return;
        }
        *p = '/';
    }
}
/* (longshot, linux) RADV_FORCE_VRS_CONFIG_FILE dropped before anything loads Vulkan. The Steam Deck's Game Mode sets it for
   Steam and everything it starts, naming a file it writes the Half Rate Shading rate to (/tmp/radv_vrs.<random>, "1x1" when
   off). When that file exists, RADV forces VRS for the device and puts that into every graphics pipeline's key, so nothing
   built without it is found, in the driver's cache or in ours: measured on a Steam Deck OLED (RADV, Mesa 26.2.0-devel), the
   same install compiled its 32,438 noted pipelines at about 20 a second (25-30 minutes) with the variable naming a file, empty
   or "1x1", and loaded them in 22 s without it or with it naming no file. The preparation (the Builder, a first start from the
   desktop) runs without it, so every start from Game Mode compiled again what it built. Dropped only when it names a file that
   exists, which is when RADV reads it; no other driver reads it. RX_VK_HALF_RATE_SHADING=1 keeps it: Steam's Half Rate Shading
   works for Longshot then (little: RADV leaves a fragment program that reads its position at full rate, and nearly all of
   ours do), and the starts in Game Mode compile their own pipelines. RADV_FORCE_VRS, a rate someone set by hand, is kept.
   The variable is named in LONGSHOT_DRIVER_ENV_SET for the renderer's driver cache line. A restart is a new start by the
   builder, from its environment: dropped again */
static void driver_env_choose(void) {
    const char *file = getenv("RADV_FORCE_VRS_CONFIG_FILE");
    struct stat st;
    if (!file || !*file || stat(file, &st) != 0) return;
    const char *keep = getenv("RX_VK_HALF_RATE_SHADING");
    if (keep && !strcmp(keep, "1")) {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: RADV_FORCE_VRS_CONFIG_FILE kept (RX_VK_HALF_RATE_SHADING=1): Steam's Half Rate Shading reaches the game, "
                 "and RADV gives every graphics pipeline another key than the preparation's, so they are compiled again");
    } else {
        snprintf(driver_env_said, sizeof driver_env_said,
                 "vk: RADV_FORCE_VRS_CONFIG_FILE=%.300s dropped: with it RADV gives every graphics pipeline another key than the "
                 "preparation's and compiles them all again; Steam's Half Rate Shading has no effect on Longshot "
                 "(RX_VK_HALF_RATE_SHADING=1 keeps it)", file);
        unsetenv("RADV_FORCE_VRS_CONFIG_FILE");
        setenv("LONGSHOT_DRIVER_ENV_SET", "RADV_FORCE_VRS_CONFIG_FILE", 1);
    }
    fprintf(stderr, "%s\n", driver_env_said);
}
int main(int argc, char **argv) {
    hos_start_mark("main");   /* (the executable and its libraries loaded: host/start_timeline.h) */
#ifndef __EMSCRIPTEN__
#endif
    {   /* (longshot) --version, --help and `longshot mod` (which points at the builder's mod tools): game/game.h
           game_mod_tool, in Rust: first, so it starts nothing of the game. -1: not the tools' command line, the game starts */
        const int tool = game_mod_tool(argc, argv);
        if (tool >= 0) return tool;
    }
    if (!game_module_first(argc, argv)) return 1;
    if (!console_cache_run(argc, argv) && !started_by_builder()) return 1;   /* (and the builder's channel ends kept from what the game starts) */
    wait_for_debugger();
    hos_start_mark("channel");
#ifdef TRACY_ENABLE
    hos_tracy_start();   /* (LONGSHOT_TRACY: the profiler's client, in the game alone: host/hos_tracy.h) */
#endif
    int hos_display_init(void);
    void hos_display_loop(void);
#ifdef __PROSPERO__
    /* (ps5) klog, the IEEE floating-point state, the splash: before anything else (host/posix/ps5_platform.c). The game
       folder is /data/grapnel once /data is granted (lot 80: /data/hookshot taken over, host/posix/ps5_data_folder.h), else
       /app0 (GetModuleFileNameA answers <root>/eboot.bin), so image.bin, romfs/, user/,
       hookshot_env.txt and the logs are found there as beside the executable on a PC. A launch has argv[0] "" and no
       program name (PS5_VulkanTemplate platform-contracts.md): game_main's loop from 1 skips it, as a program name */
    /* (the guest window first, before any thread's stack (klog's is the first) or the renderer's memory is placed: an
       unplaced reservation goes to the lowest free 4 GiB step up to 1 TiB, and could take the window's place.
       reserve_guest finds it made) */
    HOS_TRAIL_MEM("main: entered (the constructors ran: the eboot's %s first); Hookshot %s, %s; the guest window next",
                  hos_ps5_early_by(), LONGSHOT_VERSION, hos_ps5_boot ? "the boot test" : "the game");
    hos_ps5_tls_probe();   /* (while no other thread runs: host/posix/ps5_tls.c) */
    const int guest_window = hos_ps5_guest_reserve(A64_HOST_BASE, GUEST_SPACE);
    HOS_TRAIL("main: the guest window: %s", guest_window ? "reserved" : "NOT RESERVED");
    hos_ps5_start();
    HOS_TRAIL("main: klog captured, /data %s, the splash hidden", hos_ps5_data_status());
    /* (the stages every console run logs first, the game's and the boot test's: "ps5: stage <n> <what>: ...". A run that stops
       says how far it got by its last one) */
    ps5_stage("ps5: stage 1 klog: Hookshot %s, %s", LONGSHOT_VERSION, hos_ps5_boot ? "the boot test (no game code)" : "the game");
    {   /* (the write-watch table: backed by the eboot's first code, host/posix/ps5_early.c. Without it the lifted code faults at
           its first mark: stop here, and say so) */
        const char *text = NULL;
        const int dirty = hos_ps5_dirty_state(&text);
        char mem[200];
        ps5_stage("ps5: stage 1 table: the write-watch table: %s; the trail: %s%s", text, hos_ps5_trail_file(),
                  hos_ps5_trail_memory(mem, sizeof mem));
        if (dirty < 0) {
            ps5_stage("ps5: stage 1 table: the game cannot run without it: exit");
            hos_ps5_exit(1);
        }
    }
    {   /* (how the platform layer made it: host/posix/ps5_window.c, one reservation or its fallbacks) */
        struct hos_ps5_guest_stats w;
        hos_ps5_guest_stats(&w);
        static const char *const how[] = {"NOT RESERVED (the game cannot run)", "one reservation", "adjacent pieces",
                                          "the pieces granted from the base up"};
        ps5_stage("ps5: stage 2 guest window: %llu GiB at %#llx: %s (one reservation answered %#x; %u pieces); the guest's "
                  "address space ends at %llu GiB%s",
                  (unsigned long long)(w.size >> 30), (unsigned long long)w.base, guest_window ? how[w.mode & 3] : how[0],
                  (unsigned)w.whole_result, w.pieces, (unsigned long long)(w.space_end >> 30),
                  w.space_end < GUEST_SPACE ? " (SHORTER: the address regions lie below the window of the renderer's page table "
                                              "meant for them, so a shader's pointer into them reads 0)" : "");
    }
    {
        struct stat st;
        const char *root = hos_ps5_data_root();
        ps5_stage("ps5: stage 3 data root: %s (%s), the eboot as %s; /data: %s", root,
                  stat(root, &st) ? "MISSING" : S_ISDIR(st.st_mode) ? "a folder" : "NOT A FOLDER", hos_ps5_exe_path(),
                  hos_ps5_data_status());
        /* (lot 88: the RomFS is opened after stage 4 now, once the settings are in the environment: HOOKSHOT_PS5_NUP may name it) */
        hos_ps5_trail_root(root);   /* (the trail in the data root from here, its lines so far copied) */
    }
#endif
#ifdef __PROSPERO__
    {
        const int env = load_longshot_env();
        ps5_stage(env < 0 ? "ps5: stage 4 settings: no hookshot_env.txt in the data root" :
                            "ps5: stage 4 settings: hookshot_env.txt: %d settings", env);
        /* (lot 80) what stage 3's data root line said of the data folder, again: the settings name the PC the lines go to as
           well (HOOKSHOT_PS5_LOG_UDP), and stage 3 came before them. One of "there", "taken over" (/data/hookshot renamed to
           /data/grapnel), "in place" (that rename failed: /data/hookshot used as it is), "made" (new) */
        ps5_stage("ps5: stage 4 data folder: %s (the game folder %s)", hos_ps5_data_status(), hos_ps5_data_root());
        {   /* (lot 62) HOS_TSC_CLOCK=1: QueryPerformanceCounter on the time stamp counter from here, before the game's threads
               and the renderer start (host/posix/tsc_clock.h); off, the system clock as before. Its line says which */
            char clock_line[400];
            hos_ps5_tsc_clock_start(clock_line, sizeof clock_line);
            hos_ps5_trail("ps5: %s", clock_line);
        }
        {   /* (22/12/2026) HOOKSHOT_PS5_TLS_FAST: a thread's own variables by its thread pointer from here (host/posix/ps5_tls.c) */
            char tls_line[300];
            hos_ps5_tls_start(tls_line, sizeof tls_line);
            hos_ps5_trail("ps5: %s", tls_line);
        }
        hos_ps5_trail("ps5: the guest window backs %llu KiB at each first touch (HOOKSHOT_PS5_FAULT_KB, read after the settings)",
                      (unsigned long long)(hos_ps5_guest_settings() >> 10));
        {
            int hos_ps5_guest_zero_reads(void);
            hos_ps5_trail("ps5: reads of guest memory nothing wrote: %s (HOOKSHOT_PS5_ZERO_READS)",
                          hos_ps5_guest_zero_reads() ? "one shared unit of zeros, memory of its own at the first write" : "backed as writes are");
        }
        /* (lot 88) the RomFS from here, the settings read: HOOKSHOT_PS5_NUP may name the game file on another drive (stage 3
           opened it before them); and whether the driver's shader cache folder can be written */
        ps5_game_file_stage(argc, argv);
        ps5_cache_folder_probe();
    }
    {   /* (the storage broker, before anything writes in the data root. On whenever the root is a data folder it serves
           (/data/grapnel; lot 80: /data/hookshot when used in place): the console holds the title's own writes to 16 MiB/s
           past about 1 GiB, the broker wrote 2 GiB at 151 MiB/s (the platform probe PPSA99147, docs/ps5-port.md); the
           runtime's WriteFile and stdio writes of 16 KiB or more under the data folder then go through it
           (host/posix/ps5_files.c, ps5_stdio.c). HOOKSHOT_PS5_BROKER=0 in hookshot_env.txt keeps it off) */
        static const char elf[] = "/app0/hookshot-broker.elf";
        const char *want = getenv("HOOKSHOT_PS5_BROKER");
        struct stat st;
        /* (Grapnel Shot Next: off unless HOOKSHOT_PS5_BROKER=1. The broker answers on one port for the whole console, and
           the one Grapnel Shot starts serves /data/grapnel only: this title writes by itself, apart from it) */
        if (!want || strcmp(want, "1"))
            ps5_stage("ps5: stage 5 broker: off (Grapnel Shot Next: HOOKSHOT_PS5_BROKER=1 in hookshot_env.txt turns it on): the "
                      "title writes by itself");
        else if (!hb_serves_root(hos_ps5_data_root()))
            ps5_stage("ps5: stage 5 broker: off: the data root is %s, not %s or %s (the broker writes only there): the title "
                      "writes by itself", hos_ps5_data_root(), PS5_DATA_DIR, PS5_DATA_OLD_DIR);
        else if (stat(elf, &st))
            ps5_stage("ps5: stage 5 broker: %s is missing: the title writes by itself", elf);
        else {
            int detail = 0;
            const enum hb_start r = hb_start(elf, &detail);
            ps5_stage("ps5: stage 5 broker: %s (%d)%s%s%s", hb_start_name(r), detail,
                      r == HB_PRESENT || r == HB_STARTED ? ": answering on 127.0.0.1:9147 (version 2); writes of 16 KiB or more "
                                                           "under " : ": the title writes by itself",
                      r == HB_PRESENT || r == HB_STARTED ? hos_ps5_data_root() : "",
                      r == HB_PRESENT || r == HB_STARTED ? " go through it" : "");
        }
    }
    {   /* (the scheduling: main adopted by win32_posix.c, so put on HOOKSHOT_PS5_SCHED's policy as every thread it starts;
           the policy before and after, the CPUs: host/hos_thread.c, host/posix/ps5_platform.c) */
        SetThreadDescription(GetCurrentThread(), L"main");
        void hos_sched_describe(char *buf, size_t cap);
        char line[900];
        hos_sched_describe(line, sizeof line);
        ps5_stage("ps5: sched: %s", line);
    }
    if (hos_ps5_boot) return hos_ps5_boot(argc, argv);   /* (the boot test: scripts/ps5/boot) */
    ps5_stage("ps5: stage 6 game: started; the rest is in hookshot_log.txt in the data root (and in klog)");
    hos_ps5_trail_async();   /* (no thread of the game's or the renderer's waits for the console's disk from here) */
#else
    hos_game_layout();   /* (the game folder's cache/ and logs/, before anything writes there, --prepare-shaders too: longshot-game's layout.rs) */
    hos_profiling_env();   /* (HOS_PROFILE=1, host/profiling.c: the environment the builder gave, its file's lines in it) */
    {   /* (longshot) the game's test mode's switches (--mod-tests <folder>, or HOS_MOD_TESTS) and --mod-dev, before the
           options file, the sandbox and the mods are looked at (game/game.h game_start_args): -1 goes on, else the run
           did not start and this is its exit code */
        const int code = game_start_args(argc, argv);
        if (code >= 0) return code;
    }
    hos_options_choose();   /* (host/options_path.c) */
#endif
    driver_cache_room();
    driver_cache_folder();
    driver_env_choose();
    game_argc = argc, game_argv = argv;
    int prepare_shaders = 0;
    for (int i = 1; i < argc; i++) {
        if (i == 1 && !strcmp(argv[i], "--prepare-shaders")) prepare_shaders = 1;
        else if (!strcmp(argv[i], "--romfs") || !strcmp(argv[i], "--user") || !strcmp(argv[i], "--compile-shaders") ||
                 hos_settings_arg(argv[i]) == 2) i++;
    }
#ifndef __EMSCRIPTEN__
    // doc: docs/dev/reference/sandbox.md
    /* (longshot) the game's part of the sandbox (host/sandbox_linux.c), every run: the user and save folders taken (the
       builder's choice, its hello's), then the builder's word checked with the kernel, mods' network routed to the
       builder and the seccomp filter added, before SDL, the sound or Vulkan start a thread. The builder confined the
       files before the exec. Not for the builder's preparation, which runs no game. HOS_SANDBOX=strict that cannot
       confine ends the start here */
    if (!prepare_shaders) {
        user_dir_early();
        (void)hos_save_dir_choose();   /* (the save folder: the builder's, its hello's; game_main refuses a refused one) */
        if (hos_sandbox_start(argc, argv) < 0) return 1;
    }
#endif
    /* The builder's preparation worker needs Vulkan, but no SDL display. */
    const int window = prepare_shaders ? 0 : hos_display_init();
    if (window < 0) {
        hos_log_flush();
        return 1;
    }
    HANDLE t = CreateThread(NULL, 64u << 20, game_thread, NULL, 0, NULL);
    if (!t) {
        fprintf(stderr, "cannot start the game's thread\n");
        return 1;
    }
    SetThreadDescription(t, L"Game");
    if (window) hos_display_loop();   /* (does not return: the window's events until the process ends) */
    void hos_display_wait_windowless(HANDLE game);
    hos_display_wait_windowless(t);   /* (no window: the menu's Restart now and Quit, until the game's thread ends) */
    return 0;
}
#endif
