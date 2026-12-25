<h1 align="center">
  <img src="../assets/ps5/grapnel-next/icon0.png" alt="" height="150"><br>
  Grapnel Shot Next
</h1>

<p align="center"><b>Longshot's recompilation of a classic console game, running natively on a jailbroken PS5.</b><br>
Your own PC makes it, from your own copy of the game. No emulator, and no game files here.</p>

> [!NOTE]
> **Grapnel Shot Next takes the place of Grapnel Shot**, whose last version was 0.2.7. It is made anew from Longshot 4.1. On the PS5 it is
> a title of its own: it does not touch an older Grapnel Shot there, and each keeps its own saves.

## What you need

- **A PS5 with a jailbreak**: kstuff, an ELF loader, [ShadowMountPlus](https://github.com/drakmor/ShadowMountPlus) 1.7beta3 or later, and
  36 GB of free storage. It was made on a standard PS5; nobody has tried a PS5 Pro yet.
  - **On system 14.00 or later** (on the PS5: *Settings*, *System*, *System Software*, *Console Information*) you need newer tools:
    ShadowMountPlus **1.7beta13a** or later, a kstuff made for your version (kstuff-lite 1.11 and kstuff-ng 1.05 stop at 13.60), and an FTP
    server you start on the PS5 yourself, on port 2121: the one in this program does not start there. Next is not proven on 14.x yet: one
    player on 14.40 could not start it.
- **Your own copy of the game**, *The Legend of Zelda: Ocarina of Time, Nintendo Switch 2 Edition*, with its update v131072, as one `.nup`
  file. This page does not say how to get one.
- **A PC with Windows 10 or 11**, from about 2015 or later, with 8 GB of memory (16 is better) and 20 GB of free disk space. Nothing gets
  installed.

Plan about an hour, most of it waiting: half for the build, half for the copy to the PS5.

## Set it up

**1. Download** `GrapnelNext-…-windows-x64.zip` from the
[newest release](https://github.com/hypnotiqphil/PS5_GrapnelShot/releases/latest).

**2. Unzip it.** Right-click the file, *Extract All…*, and type a short folder: `C:\GrapnelNext`. This takes a few minutes.

**3. Start it.** Open the folder `GrapnelNext` that is now there and double-click `GrapnelNext.exe`. If Windows says *Windows protected your
PC*, click *More info*, then *Run anyway*: the program has no paid signature.

**4. Choose your game file, then press Build.** The program first checks your game and your PC, and tells you what is missing.

<p align="center"><img src="guide/1-game.png" alt="The first step: your game file, the folder to build in, and the checks" width="640"></p>

The build takes about half an hour on a PC with six cores and over an hour on a small one. You can use the PC meanwhile, and stop it when you
like: it goes on from there.

**5. Send it to your PS5.** Turn on the PS5 and start its jailbreak. Type the PS5's address (on the PS5: *Settings*, *Network*,
*View Connection Status*), press **Connect**, then **Send**. Use a network cable if you can: Wi-Fi is much slower.

<p align="center"><img src="guide/3-send.png" alt="The third step: the PS5's address, Connect and Send" width="640"></p>

**6. Play.** About a minute later Grapnel Shot Next is on the PS5's home screen. Its first menu asks who plays: up to four people, each with
a name and saves of their own. Under *Settings* you can choose the Switch 2's button layout.

<p align="center"><img src="guide/first-menu.jpg" alt="The first menu on the PS5: who is playing" width="640"></p>

## How it runs

Measured on a standard PS5 in December 2026:

- **75 % render resolution** (1080p, what it starts with): 55 to 60 frames a second in most places, 35 to 50 in Castle Town, the heaviest.
- **100 %** (1440p) with the upscaler MAKO: 47 to 54 in Hyrule Field, 40 to 50 in Castle Town.

**Too slow for you?** Pause the game, *System*, *Longshot Options*, *Upscaler*: **MAKO** is the fastest. The render resolution is in the first
menu too, under *Settings*.

Kokiri Forest, the Deku Tree, Hyrule Field and Castle Town have been played, for up to half an hour at a time. Later parts of the game have
not been tried yet.

## If something goes wrong

| What you see | What to do |
|---|---|
| "This folder is not complete" | You started the program from inside the zip: unzip all of it first (step 2). |
| "Smart App Control blocked…" | That Windows setting only starts programs it knows, and this one is too new. Use another PC, or decide for yourself whether to turn the setting off (*Windows Security*, *App & browser control*): it counts for every program. |
| "files are missing or changed" | An antivirus took some away. Tell it to allow the folder, then unzip the download again. |
| Your game file is refused | It must be the Switch 2 Edition with the update v131072. The program says what it found instead. |
| The build stops | Press **Go on**: it goes on where it stopped. If it stops at the same place again, press **Copy a report**. |
| "The PS5 did not answer" | Is the jailbreak started, and are the PC and the PS5 on the same network? Look at the address again. On system 14.00 or later, start an FTP server on the PS5 first (port 2121). |
| The send stops | Close the game on the PS5, then press **Send** again: what arrived is not sent twice. |
| The game is not on the home screen | Start ShadowMountPlus on the PS5 again. |
| "Please wait..." and back to the home screen | That is the PS5's own loading screen: most likely the jailbreak did not let the game start. Start kstuff again, then ShadowMountPlus, and try another homebrew title. On system 14.00 or later you need newer versions of both: see [What you need](#what-you-need). |
| The game itself has a problem | In the program's last step press **Get the PS5's logs**: one zip file, without your saves. |

For help, open an [issue](https://github.com/hypnotiqphil/PS5_GrapnelShot/issues) and add the report or the logs. Please do not ask Longshot
or Nintendo about the PS5 version: it is not theirs.

**Never share what the program makes.** Everything in the build folder comes from your game.

## Good to know

- **A newer version:** unzip it into a new folder, start it there and press **Update**, then **Send**. It remembers your game file and your
  build folder, and only what is new is built and sent: a few minutes. Your saves stay on the PS5, and a copy of them is put on your PC
  first.
- **Coming from Grapnel Shot 0.2.7:** Next goes beside it and starts with saves of its own. It leaves your old ones alone, and does not bring
  them over.
- **Free space on the PC:** once you play, you may delete the folder `work` in the build folder.
- **Remove it:** on the PC, delete the program's folder and the build folder. On the PS5, delete the title, and with a file manager the folder
  `/data/grapnel-next`: your saves are in it.

## For developers

How the download is made: [scripts/grapnel-next/make](../scripts/grapnel-next/make/README.md). The game's menus and options are described in
[Longshot's own README](../README.md). The source of the older Grapnel Shot is under the tag
[v0.2.7](https://github.com/hypnotiqphil/PS5_GrapnelShot/tree/v0.2.7).

Grapnel Shot Next is free software, GPL-3.0-or-later ([LICENSE](../LICENSE)). It is
[Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot) 4.1 with the PS5 port of [Grapnel](https://github.com/morpheus302/PS5_Grapnel) by
morpheus302, worked on since. Parts follow rimidalv333's [Longshot Oberon](https://github.com/rimidalv333/longshot-oberon), and it draws
through Mihawk's [PS5_Mesa](https://github.com/mihawk-99/PS5_Mesa). Everyone whose work is in it: [CREDITS.md](../CREDITS.md). What is in the
download, whose it is and under which licence: [NOTICE.txt](../scripts/grapnel-next/package/NOTICE.txt).

This is an unofficial fan project, not affiliated with or approved by Nintendo or Sony Interactive Entertainment. This repository contains no
game code, game data or keys.
