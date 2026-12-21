// The renderer's small lists written by a thread of their own (gpu/vk/disk_later.h): a post never waits for a write, the writes
// keep their order and are whole, a drain waits for all of them, and a slow one is told by name.
#include "../gpu/vk/disk_later.h"
#include "../gpu/vk/note_pack.h"
#include "../gpu/vk/texture_ahead.h"
#include <atomic>
#include <cstdlib>
#include <memory>
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), std::exit(1); } while (0)
using Clock = std::chrono::steady_clock;
static double ms_since(Clock::time_point t) { return std::chrono::duration<double, std::milli>(Clock::now() - t).count(); }

int main(int argc, char** argv) {
    CHECK(argc == 2);
    const std::string dir = argv[1];
    {   // a disk whose every write takes 200 ms: the thread that posts is not held
        std::atomic<int> began{0}, told{0};
        std::vector<int> order;
        disk_later::Writer w([&] { began++; }, [&](const char* what, int64_t ms) { told += std::string(what) == "slow one" && ms >= 190; });
        double worst = 0;
        for (int i = 0; i < 8; i++) {
            const auto t = Clock::now();
            w.post("slow one", [&order, i] { std::this_thread::sleep_for(std::chrono::milliseconds(200)); order.push_back(i); });
            worst = std::max(worst, ms_since(t));
        }
        CHECK(worst < 100);
        CHECK(!w.drain(50));
        CHECK(w.drain());
        CHECK(order.size() == 8);
        for (int i = 0; i < 8; i++) CHECK(order[i] == i);
        const disk_later::Counts n = w.counts();
        CHECK(began == 1 && told == 8 && n.writes == 8 && n.slow == 8 && n.longest_ns >= 190000000);
        std::printf("posts held at most %.2f ms with writes of 200 ms\n", worst);
    }
    {   // a write that throws does not end the thread; the end writes what is left; a drain with nothing asked
        int after = 0;
        disk_later::Writer w;
        CHECK(w.drain());
        w.post("bad", [] { throw std::bad_alloc(); });
        for (int i = 0; i < 100; i++) w.post("n", [&after] { after++; });
        CHECK(w.drain() && after == 100);
        { disk_later::Writer v; for (int i = 0; i < 100; i++) v.post("n", [&after] { after++; }); }
        CHECK(after == 200);
    }
    {   // the pipeline notes from several threads: every record whole and readable
        const std::string path = dir + "/notes.bin";
        constexpr size_t N = 27000;
        FILE* f = std::fopen(path.c_str(), "wb");
        const uint64_t head[2] = {1, N | note_pack::kPacked};
        std::fwrite(head, 8, 2, f);
        disk_later::Writer w;
        std::vector<std::thread> t;
        for (int k = 0; k < 4; k++)
            t.emplace_back([&, k] {
                for (int i = 0; i < 250; i++) {
                    auto rec = std::make_shared<std::vector<uint8_t>>(N);
                    const uint32_t id = (uint32_t)(k * 1000 + i + 1);
                    std::memcpy(rec->data(), &id, 4), std::memcpy(rec->data() + 20000, &id, 4);
                    w.post("note", [&f, &path, rec] { FILE* g = f; CHECK(note_pack::append(g, path, rec->data(), N, true)); });
                }
            });
        for (auto& x : t) x.join();
        CHECK(w.drain());
        std::fclose(f);
        f = std::fopen(path.c_str(), "rb");
        std::fseek(f, 16, SEEK_SET);
        std::vector<uint8_t> rec(N), scratch;
        std::vector<int> last(4, 0);
        int got = 0;
        while (note_pack::read_record(f, rec.data(), N, scratch) == 1) {
            uint32_t a, b;
            std::memcpy(&a, rec.data(), 4), std::memcpy(&b, rec.data() + 20000, 4);
            CHECK(a == b && (int)(a % 1000) == last[a / 1000] + 1);
            last[a / 1000] = a % 1000, got++;
        }
        std::fclose(f);
        CHECK(got == 1000);
    }
    {   // the drawn textures: the copy asked for is the one written, whatever is added meanwhile; the last one asked stays
        const std::string path = dir + "/drawn.bin";
        std::unordered_set<uint64_t> live;
        disk_later::Writer w;
        for (uint64_t i = 1; i <= 3000; i++) {
            live.insert(i * 7919);
            if (i % 1000 == 0) w.post("drawn", [drawn = live, path] { CHECK(mkwvk::texture_ahead::save_drawn(path.c_str(), drawn)); });
        }
        live.insert(5);
        CHECK(w.drain());
        std::unordered_set<uint64_t> back;
        CHECK(mkwvk::texture_ahead::load_drawn(path.c_str(), &back) && back.size() == 3000 && !back.count(5));
    }
    std::puts("disk_later: ok");
}
