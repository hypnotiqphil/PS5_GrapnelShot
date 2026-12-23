/* GrapnelNext.exe: Grapnel Shot Next's builder for Windows, its start. SPDX-License-Identifier: GPL-3.0-or-later

   It starts python\pythonw.exe on app\scripts\grapnel-next\package\next_window.py, both in its own folder, passes its arguments on, and
   ends: no console, no installer, nothing written outside the folder but the window's remembered choices (%LOCALAPPDATA%\GrapnelNext).
   When the folder is not whole (the .exe started from inside the zip, or a part taken away by an antivirus) it says so.

   After Grapnel Shot's launcher.c (scripts/grapnel-builder/window, main), whose idea is heydemoura's (Longshot PS5 Builder, GPL-3.0).
   Built by ../make_package.py with llvm-mingw. */
#include <windows.h>
#include <wchar.h>

static int exists(const wchar_t *path) { return GetFileAttributesW(path) != INVALID_FILE_ATTRIBUTES; }

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show) {
    (void)inst, (void)prev, (void)show;
    static wchar_t here[32768], py[32768 + 64], window[32768 + 128], cmd[3 * 32768];
    DWORD n = GetModuleFileNameW(NULL, here, 32768);
    wchar_t *slash = n && n < 32768 ? wcsrchr(here, L'\\') : NULL;
    if (!slash) return 2;
    *slash = 0;
    _snwprintf(py, sizeof py / sizeof *py, L"%ls\\python\\pythonw.exe", here);
    _snwprintf(window, sizeof window / sizeof *window, L"%ls\\app\\scripts\\grapnel-next\\package\\next_window.py", here);
    if (!exists(py) || !exists(window)) {
        MessageBoxW(NULL, L"This folder is not complete.\n\nUnzip the whole download first: right-click it, \"Extract All...\", into a folder with a "
                          L"short name, C:\\GrapnelNext for example. Then start GrapnelNext.exe from there.\n\nIf you did that, an antivirus may have "
                          L"taken a file away: README.txt says what to do.", L"Grapnel Shot Next", MB_ICONERROR);
        return 2;
    }
    _snwprintf(cmd, sizeof cmd / sizeof *cmd, L"\"%ls\" -I \"%ls\" %ls", py, window, args);
    STARTUPINFOW si = {sizeof si};
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, here, &si, &pi)) {
        wchar_t msg[512];
        _snwprintf(msg, sizeof msg / sizeof *msg, L"Windows did not start this program's own Python (error %lu). An antivirus may have blocked it: "
                   L"README.txt says what to do.", GetLastError());
        MessageBoxW(NULL, msg, L"Grapnel Shot Next", MB_ICONERROR);
        return 2;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
