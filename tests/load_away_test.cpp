// Loads away from the draws (gpu/vk/vk_programs.cpp, RX_VK_LOAD_AWAY): the loader's job, workers, create call, first-use wait and
// program_on_its_way, cut from the source by tests/test_load_away.py, on a stand-in disk whose every read takes a while. A replay
// thread draws frames of programs the game has just made; where a draw may be left out it must never read one itself.
//   load_away_test frames | must | short | nofile | unread | hurry | stress
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <random>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "../gpu/vk/compat/longshot_env.h"
#include "../gpu/vk/flat_map.h"
#include "../gpu/vk/program_life.h"

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); std::_Exit(1); } } while (0)

namespace mkwvk {
using Clock = std::chrono::steady_clock;
using VkPipeline = uint64_t;
struct PipeNote {};
struct nvn_prog {
    uint64_t serial = 0;
};
struct Program {
    uint64_t key = 0, variant = 0;
    bool compute = false, fallback = false, failed = false, dropped = false, laid_out = false;
    int64_t code_at = 0;
    uint64_t code_words = 0;
    VkPipeline compute_pipeline = 0;
    std::atomic<int> compute_state{0};
};
#include "header.inc"
ProgramCensus census;
thread_local UseCounters use_counters;
bool programs_life_flag = false, programs_load_away = false;
struct {
    int load_workers = 0, load_workers_loading = 0;
} settings;
const auto& settings_start() { return settings; }
bool programs_in_load(double* = nullptr) { return false; }
void logf(const char*, ...) {}
void SetThreadPriority(int, int) {}
int GetCurrentThread() { return 0; }
constexpr int THREAD_PRIORITY_BELOW_NORMAL = -1;
void ub_thread_off() {}
void module_ids_flush() {}
void load_wait_note(int64_t) {}
double secs(Clock::time_point) { return 0; }
std::mutex shader_mu, life_mu;
std::unordered_map<uint64_t, std::vector<std::unique_ptr<Program>>> programs;

// ---- the disk ----
std::mutex disk_mu;
std::unordered_map<uint64_t, std::vector<DiskRecord>> disk_records, disk_taken;
bool disk_on = true, disk_opens = true, disk_reads = true;
int disk_read_us = 1500;
void disk_init() {}
std::atomic<int> read_by_draws{0}, read_by_workers{0}, translated{0}, kept_ready{0}, deferred{0}, dropped{0}, fallbacks{0};
std::mutex once_mu;
std::unordered_set<int64_t> read_once;
FILE* own_handle(const std::string&, int) { return disk_opens ? stdin : nullptr; }
std::string program_cache_path() { return ""; }
std::string pipe_notes_file() { return ""; }
#include "disk.inc"
void program_cache_read(FILE*, std::mutex*, uint64_t key, const std::vector<DiskRecord>& recs, std::vector<std::unique_ptr<Program>>& out) {
    for (const DiskRecord& d : recs) {
        std::this_thread::sleep_for(std::chrono::microseconds(disk_read_us));
        (use_counters.background ? read_by_workers : read_by_draws)++;
        {
            std::lock_guard lk(once_mu);
            CHECK(read_once.insert(d.at).second);   // (no record is read twice: the second reader would find none and translate)
        }
        if (!disk_reads) continue;
        auto p = std::make_unique<Program>();
        p->key = key, p->variant = (uint64_t)d.at, p->fallback = d.kind == 4;
        out.push_back(std::move(p));
    }
}
std::unique_ptr<Program> program_cache_read_light(FILE*, std::mutex*, uint64_t, const DiskRecord&) { return nullptr; }
bool program_cache_variant(FILE*, uint64_t, const DiskRecord& d, uint64_t* v) { return *v = (uint64_t)d.at, true; }
bool program_cache_complete_unshared(Program&, FILE*) { return true; }
uint64_t program_cache_code_in_record(int64_t, uint64_t words) { return words * 4; }
namespace module_ids {
struct Id {
    uint32_t n = 0;
    uint8_t bytes[32]{};
};
}
bool module_id_known(uint64_t, uint64_t, module_ids::Id*) { return false; }
VkPipeline compute_pipeline_by_module_id(const Program&, const uint8_t*, uint32_t) { return 0; }
void program_layout(Program& p) { p.laid_out = true; }
std::atomic<int> ahead{0}, ahead_now{0};
bool fallback_pipelines_from_caches(Program& p) {
    CHECK(p.laid_out);   // (their layout is made first)
    if (p.variant % 2) return false;   // (no cache has every other one's)
    return fallbacks++, true;
}
bool fallback_pipelines_ahead(Program& p) {
    CHECK(ahead_now++ == 0 && use_counters.background);   // (one at a time, never on the thread replaying)
    CHECK(p.key && p.variant % 2);
    std::this_thread::sleep_for(std::chrono::milliseconds(2));
    ahead_now--;
    return ahead++, true;
}
bool pipe_note_at(FILE*, int64_t, PipeNote*) { return true; }
bool note_key_holds(const Program&, const PipeNote&) { return true; }
bool pipeline_keep_ready(uint64_t, VkPipeline) { return kept_ready++, true; }
void pipeline_defer(uint64_t) { deferred++; }
bool drop_loaded_modules_on() { return true; }
size_t program_cache_drop_loaded(Program& p) { return p.dropped = true, dropped++, 2; }
struct Source final : PipelineSource {
    const char* name() const override { return "test"; }
    VkPipeline graphics(const Program&, const PipeNote&) override { return 1; }
    VkPipeline compute(const Program&) override { return 0; }
};
PipelineSource& pipeline_source() {
    static Source s;
    return s;
}

// ---- the game's programs: a program's code is its number, its key that and the types it is drawn with ----
std::mutex made_mu;
std::unordered_map<uint64_t, uint64_t> made_code;   // by serial
std::atomic<int> keys_asked{0};
uint64_t key_of(uint64_t code, const uint32_t vattr[16], const uint8_t types[8]) {
    return (code * 1000003 + vattr[0] * 31 + types[0]) * 0x9E3779B97F4A7C15ull | 1;
}
uint64_t program_created_key(uint64_t serial, const uint32_t vattr[16], const uint8_t types[8]) {
    keys_asked++;
    std::lock_guard lk(made_mu);
    const auto it = made_code.find(serial);
    return it == made_code.end() ? 0 : key_of(it->second, vattr, types);
}
#include "programs.inc"

void create(uint64_t serial, uint64_t code) {   // (programs_created, on the game's thread)
    {
        std::lock_guard lk(made_mu);
        made_code[serial] = code;
    }
    CreatedProgram made;
    made.ok = true, made.stages = 2, made.codes[0] = code;
    load_at_create(nvn_prog{serial}, made);
}
void forget(uint64_t serial) {   // (programs_freed)
    {
        std::lock_guard lk(made_mu);
        made_code.erase(serial);
    }
    std::lock_guard lk(life_mu);
    table.free(serial);
}
/// program_for: what a draw does once it is not left out (vk_shader.cpp program_pick, vk_progcache.cpp program_cache_load)
Program* pick(uint64_t key) {
    std::lock_guard lk(shader_mu);
    auto& v = programs[key];
    if (v.empty()) {
        programs_load_wait(key);
        const std::vector<DiskRecord> recs = program_cache_take(key, program_cache_records(key));
        if (!recs.empty()) program_cache_read(stdin, nullptr, key, recs, v);
    }
    if (v.empty()) translated++, v.push_back(std::make_unique<Program>());
    CHECK(translated || v[0]->laid_out || read_by_draws);
    return v[0].get();
}
}   // namespace mkwvk
using namespace mkwvk;

namespace {
constexpr int kSignatures = 2;
Signature sigs[kSignatures];
int64_t next_at = 1000;
/// n programs from code on kept by the preparation, `variants` records a key, for signature s; noted: with two noted pipelines
void prepare(uint64_t code, int n, int s, bool noted, int variants = 1, uint32_t kind = 0) {
    for (int i = 0; i < n; i++) {
        const uint64_t key = key_of(code + i, sigs[s].vattr, sigs[s].color_types);
        index_kept.insert(key);
        for (int v = 0; v < variants; v++) {
            const int64_t at = next_at++;
            disk_records[key].push_back({at, 100, kind});
            if (noted && !v) index_notes[key].push_back({1, (uint64_t)at, key ^ 1}), index_notes[key].push_back({2, (uint64_t)at, key ^ 2});
        }
    }
}
/// programs_index's end: loads away from the draws, the workers
void begin() {
    for (int s = 0; s < kSignatures; s++) index_signatures.push_back(sigs[s]);
    programs_load_away = load_away_wanted();
    index_ready = true;
    workers_started = true;
    for (int i = 0; i < workers_count(); i++) std::thread(load_worker, i).detach();
}
bool may = true;
int asked_may = 0;
bool may_leave_out(const void* p) { return asked_may++, *static_cast<const bool*>(p); }
/// One draw; false: left out
bool draw(uint64_t serial, uint64_t code, int s, const bool& may_be = may) {
    if (programs_load_away && program_on_its_way(nvn_prog{serial}, sigs[s].vattr, sigs[s].color_types, may_leave_out, &may_be)) {
        CHECK(may_be);
        return false;
    }
    CHECK(pick(key_of(code, sigs[s].vattr, sigs[s].color_types)));
    return true;
}
/// Frames of every program until none is left out; how many it took. The longest frame in us
int frames(uint64_t serial, uint64_t code, int n, int s, int64_t* longest) {
    for (int f = 1;; f++) {
        CHECK(f < 20000);
        int left_out = 0;
        const auto t0 = Clock::now();
        for (int i = 0; i < n; i++) left_out += !draw(serial + i, code + i, s);
        *longest = std::max<int64_t>(*longest, std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - t0).count());
        if (!left_out) return f;
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
}
long long n(const std::atomic<int64_t>& a) { return a.load(); }
}   // namespace

int main(int argc, char** argv) {
    const std::string mode = argc > 1 ? argv[1] : "";
    for (int s = 0; s < kSignatures; s++) sigs[s].vattr[0] = 7 + s, sigs[s].color_types[0] = (uint8_t)(1 + s);
    int64_t longest = 0;
    if (mode == "frames" || mode == "must") {
        // 60 programs with noted pipelines, 40 the preparation kept with none (read at a first draw), 10 fallback ones, two variants each
        prepare(100, 60, 0, true, 2), prepare(200, 40, 0, false, 2), prepare(300, 10, 0, true, 2, 4);
        begin();
        CHECK(programs_load_away && workers_count() == 3);
        for (int i = 0; i < 60; i++) create(1000 + i, 100 + i);
        for (int i = 0; i < 40; i++) create(2000 + i, 200 + i);
        for (int i = 0; i < 10; i++) create(3000 + i, 300 + i);
        CHECK(n(census.units_queued) == 70 && n(census.units_nothing) == 40);
        may = mode == "frames";
        const int a = frames(1000, 100, 60, 0, &longest), b = frames(2000, 200, 40, 0, &longest), c = frames(3000, 300, 10, 0, &longest);
        CHECK(translated == 0 && (int)read_once.size() == 220 && jobs_in_flight == 0 && job_by_key.empty());
        CHECK(kept_ready + deferred == 140 && fallbacks == 10);
        for (int i = 0; may && i < 2000 && n(census.fallbacks_ahead) < 10; i++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        if (may) {
            CHECK(ahead == 10 && n(census.fallbacks_ahead) == 10);   // (compiled ahead once nothing was left to read)
            CHECK(read_by_draws == 0 && b > 1);   // (the replay thread read nothing)
            CHECK(n(census.units_run_by_draw) == 0 && n(census.units_waited) == 0 && deferred == 0 && dropped == 70);
            CHECK(n(census.away_asked) == 40 && n(census.away_draws) > 0);
        } else {   // (targets made this frame: no draw may be left out, each has its program when it goes on)
            CHECK(a == 1 && b == 1 && c == 1 && n(census.away_draws) == 0 && n(census.away_asked) == 0 && read_by_draws >= 80);
        }
        // drawn again: nothing asked, no lock taken for a key (the bound serial is known), and none of the rule for leaving out
        // (a draw that read its program itself: known at the one after it)
        CHECK(frames(1000, 100, 60, 0, &longest) == 1);
        const int asked = keys_asked, rule = asked_may;
        CHECK(frames(1000, 100, 60, 0, &longest) == 1 && keys_asked == asked && asked_may == rule);
        // the same program with other types: another key, which the preparation has not: a translation, once
        CHECK(draw(1000, 100, 1) && translated == 1 && draw(1000, 100, 1) && translated == 1);
        // let go by the game and made again: another serial of the same code, no load
        forget(1005), create(5005, 105);
        CHECK(draw(5005, 105, 0) && translated == 1 && (int)read_once.size() == 220);
        // a serial with no create call, or freed since: as before, the draw's own
        CHECK(draw(9999, 101, 0) && translated == 1);
        std::printf("%s: %d, %d and %d frames until all was drawn, the longest %.1f ms; %d records read by workers, %d by draws; %lld "
                    "draws left out\n", mode.c_str(), a, b, c, longest / 1000.0, read_by_workers.load(), read_by_draws.load(), n(census.away_draws));
    } else if (mode == "short") {   // (less memory free than RX_VK_LOAD_ROOM_MB: nothing read ahead, everything at its first draw)
        prepare(100, 50, 0, true);
        begin();
        for (int i = 0; i < 50; i++) create(1000 + i, 100 + i);
        while (n(census.load_put_off) != 50 || jobs_in_flight) std::this_thread::yield();
        CHECK(read_once.empty() && job_by_key.empty());
        const int f = frames(1000, 100, 50, 0, &longest);
        CHECK(translated == 0 && read_by_draws == 0 && read_by_workers == 50 && n(census.away_asked) == 50 && kept_ready == 100);
        forget(1003), create(5003, 103);   // (made again: loaded already)
        CHECK(draw(5003, 103, 0) && translated == 0);
        std::printf("short: 50 loads put off, read at their first draws by the workers, %d frames\n", f);
    } else if (mode == "nofile" || mode == "unread") {
        // (the workers cannot open the file: each draw reads its own, as before; or the records do not read: each translated once.
        // Never left out for ever)
        prepare(100, 20, 0, true), prepare(200, 20, 0, false);
        disk_opens = mode != "nofile", disk_reads = mode != "unread";
        begin();
        for (int i = 0; i < 20; i++) create(1000 + i, 100 + i), create(2000 + i, 200 + i);
        const int a = frames(1000, 100, 20, 0, &longest), b = frames(2000, 200, 20, 0, &longest);
        CHECK(translated == (mode == "unread" ? 40 : 0) && read_by_draws == (mode == "nofile" ? 40 : 0));
        std::printf("%s: %d and %d frames, %d read by draws, %d translated\n", mode.c_str(), a, b, read_by_draws.load(), translated.load());
    } else if (mode == "hurry") {   // (a room's 600 programs queued, and one of them in view: it is not the 600th to come)
        disk_read_us = 3000;
        prepare(1000, 600, 0, true);
        begin();
        for (int i = 0; i < 600; i++) create(10000 + i, 1000 + i);
        int f = 0;
        while (!draw(10599, 1599, 0)) f++, std::this_thread::sleep_for(std::chrono::milliseconds(1));
        const int before = read_by_workers;
        CHECK(before < 40 && n(census.away_hurried) == 1);
        const auto t0 = Clock::now();
        while (read_by_workers < 600) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        const double rest = std::chrono::duration<double, std::milli>(Clock::now() - t0).count();
        CHECK(rest > 600 * 3.0 / 2 * 0.6);   // (and only two read ahead: the third is for what a draw waits for)
        std::printf("hurry: drawn after %d frames and %d loads of 600; the rest took %.0f ms\n", f, before, rest);
    } else if (mode == "stress") {   // (two recording threads, the game making and freeing, draws that may and may not be left out)
        disk_read_us = 60;
        prepare(1, 1500, 0, true), prepare(1, 1500, 1, false, 2), prepare(2000, 1500, 0, false, 1, 4);   // (the last mesh fallback ones)
        begin();
        std::atomic<int> made{0};
        std::atomic<bool> over{false};
        std::thread game([&] {
            std::mt19937 r(1);
            for (int i = 0; i < 3500; i++) {
                create(10000 + i, 1 + i);
                made = i + 1;
                if (r() % 8 == 0 && i > 50) forget(10000 + r() % (i - 40));
                if (r() % 4 == 0) std::this_thread::sleep_for(std::chrono::microseconds(r() % 700));
            }
            over = true;
        });
        std::vector<std::thread> replay;
        std::atomic<int64_t> drawn{0}, left_out{0};
        for (int t = 0; t < 2; t++)
            replay.emplace_back([&, t] {
                std::mt19937 r(100 + t);
                for (int k = 0; !over || k < 40000; k++) {
                    const int m = made;
                    if (!m) continue;
                    const int i = r() % 3 ? std::max(0, m - 1 - (int)(r() % 60)) : (int)(r() % m), s = r() % 2;
                    const bool may_be = r() % 5 != 0;
                    draw(10000 + i, 1 + i, s, may_be) ? drawn++ : left_out++;
                }
            });
        game.join();
        for (auto& t : replay) t.join();
        // everything the preparation kept, drawn with once more: none left out for ever, none read twice, none of it translated
        for (int s = 0; s < 2; s++)
            for (int i = 0; i < 3500; i++) {
                for (int f = 0; !draw(10000 + i, 1 + i, s); f++) {
                    CHECK(f < 20000);
                    std::this_thread::sleep_for(std::chrono::milliseconds(1));
                }
                const int code = 1 + i;
                const bool kept = code <= 1500 || (!s && code >= 2000 && code < 3500);
                const auto& v = programs[key_of(1 + i, sigs[s].vattr, sigs[s].color_types)];
                CHECK(kept ? v.size() == (s ? 2u : 1u) && v[0]->key : v.size() == 1);
            }
        CHECK((int)read_once.size() == 1500 + 3000 + 1500 && translated == 500 + 2000);
        std::printf("stress: %lld draws, %lld left out; %d records read by workers, %d by draws; %lld hurried, %lld asked\n", (long long)drawn,
                    (long long)left_out, read_by_workers.load(), read_by_draws.load(), n(census.away_hurried), n(census.away_asked));
    } else {
        return 2;
    }
    std::fflush(stdout);
    std::_Exit(0);   // (the workers wait for ever: no destructor of theirs is run)
}
