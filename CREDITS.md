# Credits

Grapnel Shot Next is a small layer on a great deal of other people's work. Thank you all.

## What it is made from

Grapnel Shot Next is a modified version of **Longshot 4.1** ([MagicBeanDev/Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot),
commit `f88e6e3a4a` of 2026-11-17). The PS5 host and renderer of **Grapnel 0.2.6**
([morpheus302/PS5_Grapnel](https://github.com/morpheus302/PS5_Grapnel), commit `1c1ef33`) were brought onto it on 2026-12-11, and both have
been changed since. Every change is a commit of this repository, with its date and its reason.

    Hookshot: Copyright (C) 2026 NotRexed and the Hookshot contributors
    Longshot: Copyright (C) 2026 the Longshot contributors
    Grapnel: Copyright (C) 2026 morpheus302 and the Grapnel contributors
    Grapnel Shot, Grapnel Shot Next: Copyright (C) 2026 the Grapnel Shot contributors

It is free software, GPL-3.0-or-later ([LICENSE](LICENSE)), without any warranty. The parts of others in this repository keep their own
licences and notices, in their folders or their files' headers.

## The game's recompilation

- **[Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot)** and its contributors (Magic Bean): everything that runs on the console but
  the PS5 layer: the translation of the game's code, the reimplemented system software, the Vulkan renderer, the menus and options. The
  people Longshot thanks are in [its own README](README.md#credits), and these thanks are ours too: NotRexed's Hookshot, Eden and
  Eglantine, suyu, EvilOOT and many more.

## The PS5

- **[morpheus302](https://github.com/morpheus302)**: [Grapnel](https://github.com/morpheus302/PS5_Grapnel), the port to the PS5 that Next's
  PS5 part began as, and the console toolchain (Grapnel's kit 0.3.3) it is still built with.
- **[mihawk-99](https://github.com/mihawk-99)** (Mihawk), without whom there would be no Vulkan on a jailbroken PS5 for this to run on:
  [PS5_Mesa](https://github.com/mihawk-99/PS5_Mesa) (RADV on the PS5), [PS5_Vulkan](https://github.com/mihawk-99/PS5_Vulkan) (the link, the
  native tool, `libc.prx`), [PS5_PayloadSDK](https://github.com/mihawk-99/PS5_PayloadSDK) (the platform layer) and
  [PS5_VulkanTemplate](https://github.com/mihawk-99/PS5_VulkanTemplate) (controller and sound, `host/posix/hos_sdl_ps5.c`). The clock
  (`host/posix/tsc_clock.h`) is after his in heydemoura's PS5_Longshot, and the microphone (`host/posix/ps5_mic.h`) after his
  [PS5_RetroArch](https://github.com/mihawk-99/PS5_RetroArch)'s.
- **[rimidalv333](https://github.com/rimidalv333)**: [Longshot Oberon](https://github.com/rimidalv333/longshot-oberon) (GPL-3.0), after which
  the shader modules are kept packed, reflections are drawn on every Nth round, ended threads give their stacks back, and FFmpeg is built
  for the console.
- **[ps5-payload-dev](https://github.com/ps5-payload-dev)**: the payload SDK, the ELF loader, and John Törnblom's
  [ftpsrv](https://github.com/ps5-payload-dev/ftpsrv), which the program sends to a PS5 that has no FTP server running.
- **[heydemoura/PS5_Longshot](https://github.com/heydemoura/PS5_Longshot)** (Heyde Moura): the PS5 port of Longshot whose builder was the model
  for Grapnel's (its kit, its steps, its checks) and so for this one, and **BXYMartin**, whose PR #49 there brought the in-place readback
  parts (`gpu/vk/vk_memory.cpp`).
- **[bizkut](https://github.com/bizkut)**: Forever Launcher's write broker (ps5-forever), which the storage broker is adapted from
  (`host/posix/ps5_broker*`).
- **BlackBearReloaded**: ps5-native-app-boilerplate, after which PS5_Vulkan generates `libc.prx`.
- **[mateo-cogeanu/ProsperoCraft](https://github.com/mateo-cogeanu/ProsperoCraft)**: its notes on the console's microphone service.
- **[drakmor/ShadowMountPlus](https://github.com/drakmor/ShadowMountPlus)**, **kstuff** and **elfldr**: the tools on the console it needs, each
  by its own authors.

## The download for Windows

LLVM (llvm-mingw), Python, FFmpeg, dav1d, the Vulkan headers, Rust's library and crates: each is named with its licence and its source in
[NOTICE.txt](scripts/grapnel-next/package/NOTICE.txt), and their texts are in the download's folder `LICENSES`.
