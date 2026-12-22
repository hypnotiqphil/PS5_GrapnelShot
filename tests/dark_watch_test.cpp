// gpu/vk/dark_watch.h: a part of the picture that goes black and stays so (test_dark_watch.py)
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "../gpu/vk/dark_watch.h"
using mkwvk::DarkWatch;
#define CHECK(x) do { if (!(x)) { std::printf("line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

constexpr int W = 64, H = 36;
struct Run {
    DarkWatch watch;
    int began = 0, over = 0, last = 0, blocks = 0;
    DarkWatch::Said show(int level, int x0 = 0, int y0 = 0, int x1 = 0, int y1 = 0, int inside = 0) {   // (one picture: level, and a box in it)
        std::vector<uint8_t> p(W * H * 3, (uint8_t)level);
        for (int y = y0; y < y1; y++) for (int x = x0; x < x1; x++) for (int c = 0; c < 3; c++) p[(y * W + x) * 3 + c] = (uint8_t)inside;
        const auto s = watch.next(p.data(), W, H, 12);
        began += s.began, over += s.over; if (s.over) last = s.frames; if (s.blocks > blocks) blocks = s.blocks;
        return s;
    }
};

int main() {
    { Run r; for (int i = 0; i < 100; i++) r.show(90); for (int i = 0; i < 5; i++) r.show(0); for (int i = 0; i < 100; i++) r.show(90);
      CHECK(r.began == 1 && r.over == 1 && r.last == 5 && r.blocks == 12); }                        // all black for five pictures
    { Run r; for (int i = 0; i < 100; i++) r.show(90); r.show(0); r.show(90);
      CHECK(r.began == 1 && r.over == 1 && r.last == 1); }                                          // for one
    { Run r; for (int i = 0; i < 100; i++) r.show(90); for (int i = 0; i < 7; i++) r.show(90, 0, 0, 32, 24, 2); r.show(90);
      CHECK(r.began == 1 && r.last == 7 && r.blocks == 4); }                                        // a part of it: two by two blocks
    { Run r; for (int i = 0; i < 400; i++) r.show(60 + (i / 4) % 60); for (int i = 0; i < 60; i++) r.show(120 - i); for (int i = 0; i < 200; i++) r.show(30);
      CHECK(!r.began); }                                                                            // the light changes, a darker wall: no
    { Run r; for (int i = 0; i < 100; i++) r.show(8); for (int i = 0; i < 50; i++) r.show(0);
      CHECK(!r.began); }                                                                            // hardly lit before: no
    { Run r; for (int i = 0; i < 100; i++) r.show(90); for (int i = 0; i < 2000; i++) r.show(1);
      CHECK(r.began == 1 && r.over == 1 && r.last == DarkWatch::PLACE); }                           // a dark place: said once, then it is the place's own
    { Run r; for (int i = 0; i < 20; i++) r.show(90); r.show(0);
      CHECK(!r.began); }                                                                            // nothing known yet
    { Run r; for (int i = 0; i < 60; i++) r.show(0); for (int i = 0; i < 200; i++) r.show(i < 80 ? i : 80);
      CHECK(!r.began); }                                                                            // a fade in from black
    { Run r; for (int i = 0; i < 100; i++) r.show(90); for (int k = 0; k < 6; k++) { for (int i = 0; i < 3; i++) r.show(0); for (int i = 0; i < 3; i++) r.show(90); }
      CHECK(r.began == 6 && r.over == 6 && r.last == 3); }                                          // flicker: every one of them
    std::puts("ok");
}
