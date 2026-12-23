// (tests/test_hold_broken.py) gpu/vk/hold_broken.h: a frame with a render target missing is not shown, but never more than so many in a row
#include "gpu/vk/hold_broken.h"
#include <cassert>
#include <cstdio>
int main() {
    HoldBroken r;
    for (int i = 0; i < 100; i++) assert(!r.hold(false, 8));
    // one alone, as in Castle Town: not shown, the next is
    assert(r.hold(true, 8) && !r.hold(false, 8) && r.held == 1 && r.broken == 1);
    // a run of thirty: eight are held, then all are shown until a whole one has come
    int held = 0, first_shown = -1;
    for (int i = 0; i < 30; i++) {
        const bool h = r.hold(true, 8);
        held += h;
        if (!h && first_shown < 0) first_shown = i;
        assert(h == (i < 8));
    }
    assert(held == 8 && first_shown == 8 && r.held == 9 && r.broken == 31);
    assert(!r.hold(false, 8) && r.hold(true, 8));
    // off: every one is shown
    HoldBroken off;
    for (int i = 0; i < 20; i++) assert(!off.hold(i % 2, 0));
    assert(off.held == 0 && off.broken == 10);
    std::puts("hold_broken: ok");
}
