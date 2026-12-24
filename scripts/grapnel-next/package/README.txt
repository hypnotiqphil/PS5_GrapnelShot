Grapnel Shot Next @VERSION@ for Windows
======================================

This makes the PS5 version of The Legend of Zelda: Ocarina of Time (the Nintendo Switch 2 Edition) on your own PC, from your own copy
of the game, and sends it to your PS5. The game itself is not in this download.

It takes the place of Grapnel Shot 0.2.7. On the PS5 it is a title of its own: it does not touch an older Grapnel Shot there, and each
keeps its own saves.


What you need
-------------
- A PC with Windows 10 or 11, from about 2015 or later, with 8 GB of memory (16 is better) and 20 GB of free disk space.
- Your own copy of the game with its update v131072, as one .nup file.
- A PS5 with a jailbreak, kstuff and ShadowMountPlus (1.7beta3 or later; 1.7beta4 for a game on the extension disk), with 36 GB of free
  storage. It was made on a standard PS5. Nobody has tried a PS5 Pro yet.


What to do
----------
1. Unzip the whole download: right-click it, "Extract All...", into a folder with a short name, C:\GrapnelNext for example.
2. Double-click GrapnelNext.exe.
3. Choose your .nup file. The program checks it and your PC by itself. Press Build. This takes about half an hour on a PC with six cores
   and over an hour on a small one.
4. Turn on your PS5 and start its jailbreak. Type the PS5's address, press Connect, then Send.
5. Start Grapnel Shot Next from the PS5's home screen.


If Windows says "Windows protected your PC"
-------------------------------------------
GrapnelNext.exe has no paid signature. Click "More info", then "Run anyway".

If it says "Smart App Control blocked an app": that Windows setting only starts programs it knows, and this one is too new. Use another PC,
or decide for yourself whether to turn the setting off (Windows Security, App & browser control): it counts for every program.


If an antivirus takes a file away
---------------------------------
The folder has a compiler and small tools (clang.exe, ld.lld.exe, llvm-ar.exe, ps5-native-tool.exe, grapnel-next-builder.exe,
longshot-game.exe) that few PCs have, and an antivirus may not know them. If the program says that files are missing, tell the antivirus
to allow this folder, then unzip the download again.


If something goes wrong
-----------------------
- Press "Go on" or "Send" again first: the work goes on where it stopped.
- "Copy a report" at the bottom of the window copies what happened, without your name. Paste it where you ask for help.
- If the game itself has a problem: step 4, "Get the PS5's logs", makes one zip file to attach. No saves are in it.


Good to know
------------
- What this builds comes from your game. Never share it.
- Your saves stay on the PS5 when you send a new build. A copy of them is put on this PC first, in the build folder under
  ps5\console-saves.
- A new version: unzip it into a new folder, start it there and press Update. The window remembers your game file and your build folder;
  keep them. Only what is new is built and sent.
- To free space on the PC once you play: delete the folder "work" in the build folder.
- To remove everything from the PC: delete this folder and the build folder. The window's own choices are in %LOCALAPPDATA%\GrapnelNext.


Without the window
------------------
Open a command prompt in this folder:

  python\python.exe -I app\scripts\grapnel-next\package\next_build.py --nup "D:\game.nup" --out "C:\GrapnelNext-Build"
  python\python.exe -I app\scripts\grapnel-next\send_next.py --help


Free software: GPL-3.0-or-later. NOTICE.txt and LICENSES\ say what each part is and where its source is; app\CREDITS.md thanks everyone
whose work is in it.
