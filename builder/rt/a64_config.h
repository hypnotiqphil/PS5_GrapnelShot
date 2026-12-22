/* The lift ABI's fixed choices. The runtime (the host, built once in CI) and every lift's IR agree on them, so a game
   module made on a player's PC loads into any runtime of the same ABI id (docs/dev/reference/builder.md, "The runtime
   and the game module"). builder/crates/llvm's `abi` holds the same values: a lift asked for others is refused, and the
   ABI id hashes this file. Do not define these on the command line. */
#ifndef A64_CONFIG_H
#define A64_CONFIG_H
#ifndef __PROSPERO__
#define A64_HOST_BASE 0x100000000000ULL   /* where guest address 0 is */
#else
/* (Grapnel Shot Next) the console's: its user address space ends at 0xFC_0000_0000 (1008 GiB), so the window is at 496 GiB
   and its 512 GiB end right there. At 512 GiB (Grapnel's, nx2/toolchain_ps5.py GUEST_BASE) the last 16 GiB were refused, the
   guest's address space ended at 496 GiB, and its address regions, handed out from the top, lay wholly below the window of
   the renderer's page table meant for them (496 to 512 GiB, gpu/vk/page_table_census.h kPageWindows, fixed in the shaders):
   every pointer a shader followed into them read 0. The meshes are there: the culling took their meshlets' boxes for points,
   and the distant rocks, trees and houses of Kokiri went dark or vanished by the camera's angle (2026-12-21).
   Its lift is written with the same (builder/crates/llvm abi::MEMORY_BASE_PS5, which the build takes with RX_TARGET=ps5); its
   game is linked whole into the title, never a module loaded by another runtime */
#define A64_HOST_BASE 0x7C00000000ULL
#endif
#define A64_DIRTY_PAGES 0x8000000ULL   /* the page marks' table: a byte per 4 KB page */
#define A64_WRITE_TRACK 1   /* (stores mark their pages: always) */
#define A64_MARK_BITMAP 1   /* only stores whose first or last byte is on a GPU page mark */
#define A64_POLLING 1   /* back edges poll for an interrupt */
#endif
