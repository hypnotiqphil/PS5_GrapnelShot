// The meshlets' hidden-check and what it is given (gpu/vk/hidden_check.h): the live line read, the block's copy changed where it
// is asked and nowhere else, a block told right, two readings compared.
#include "../gpu/vk/hidden_check.h"
#include <vector>
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), std::exit(1); } while (0)
using namespace hidden_check;

static std::vector<uint8_t> block(int w, int h, float depth) {
    std::vector<uint8_t> b(0x3500, 0);
    set_word(b.data(), kSize, (uint32_t)w), set_word(b.data(), kSize + 4, (uint32_t)h);
    set_word(b.data(), kTests, 0x3a);
    for (int i = 0; i < w * h; i++) std::memcpy(b.data() + kGrid + i * 4, &depth, 4);
    return b;
}

int main() {
    // the line
    CHECK(parse(nullptr) == Ask{} && parse("") == Ask{} && parse("\n") == Ask{} && parse("what") == Ask{});
    CHECK((parse("2") == Ask{2, 0, 0}) && (parse("1\r\n") == Ask{1, 0, 0}));
    CHECK((parse("5 30 7\n") == Ask{5, 0x30, 7}) && (parse("0 0 3") == Ask{0, 0, 3}));
    CHECK(parse("99").ways == (99u & 15u));
    CHECK(!parse("0 0 3").copies() && !parse("8").copies() && parse("1").copies() && parse("2").copies() && parse("4").copies());
    CHECK(parse("0 10").copies());
    CHECK(told(Ask{}) == "as now" && told(parse("3")).find("everything drawn") != std::string::npos);
    CHECK(told(parse("0 20")).find("0x20") != std::string::npos);

    // the copy: only what is asked changes
    const std::vector<uint8_t> was = block(64, 36, 12.5f);
    const auto changed = [&](const char* line) {
        std::vector<uint8_t> b = was;
        patch(parse(line), b.data(), b.size());
        return b;
    };
    CHECK(changed("0") == was && changed("1") == was && changed("8") == was);
    {
        const auto b = changed("2");
        CHECK(word(b.data(), kDrawAllWord) == kDrawAllBit);
        const Diff d = diff(was.data(), b.data(), was.size());
        CHECK(d.head == 1 && d.grid == 0 && d.first == kDrawAllWord);
    }
    {
        const auto b = changed("4");
        const Diff d = diff(was.data(), b.data(), was.size());
        CHECK(d.head == 0 && d.grid == (was.size() - kGrid) / 4 && d.first == kGrid);
        CHECK(look(b.data(), b.size()).lo > 1e29f);
    }
    {
        const auto b = changed("0 30");
        CHECK(word(b.data(), kTests) == 0x0a && diff(was.data(), b.data(), was.size()).head == 1);
    }
    {   // a block with no grid is left alone
        std::vector<uint8_t> small(kGrid, 7), as = small;
        patch(parse("6 ff"), small.data(), small.size());
        CHECK(small == as && look(small.data(), small.size()).cells == 0);
    }

    // a block told
    Look l = look(was.data(), was.size());
    CHECK(l.w == 64 && l.h == 36 && l.fits && l.cells == 64 * 36 && l.lo == 12.5f && l.hi == 12.5f && !l.zero && !l.bad && !l.all && l.tests == 0x3a);
    std::vector<uint8_t> b = was;
    const float odd[4] = {0.0f, -3.0f, INFINITY, NAN};
    std::memcpy(b.data() + kGrid, odd, sizeof odd);
    l = look(b.data(), b.size());
    CHECK(l.zero == 1 && l.flagged == 1 && l.bad == 2 && l.lo == 0 && l.hi == 12.5f);
    set_word(b.data(), kSize, 0x6f6f6f6f);   // (memory not written yet)
    l = look(b.data(), b.size());
    CHECK(!l.fits && l.cells == (b.size() - kGrid) / 4 && told(l).find("not in the block") != std::string::npos);
    set_word(b.data(), kSize, 0xffffffff);
    CHECK(look(b.data(), b.size()).cells == 0);
    CHECK(told(diff(was.data(), was.data(), was.size())) == "the same");
    std::puts("hidden_check: ok");
}
