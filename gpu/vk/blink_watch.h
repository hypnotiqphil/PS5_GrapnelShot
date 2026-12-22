// SPDX-License-Identifier: GPL-3.0-or-later
// (Grapnel Shot Next, 2026-12-21) RX_VK_BLINK_WATCH=1: which draws are there in one frame, gone (or fewer) in the next and back
// in the one after, and under which of the renderer's ways of running they are. Diagnostic; off by default.
//
// On the PS5 distant rocks and trees of Kokiri Forest vanished for single frames, the dark wall behind them showing (a video of
// it: both rocks beside the tunnel gone in the same frames, everything else steady). Such a draw is either not in the game's
// command stream that frame (the CPU left it out), or there for nothing (an instance count of 0: the GPU's culling; a render
// condition not met), or there and whole (then what it reads is wrong): the three are told apart here, and counted by mode, so one run says what cures it.
//
// A piece is a draw's geometry in a pass: (pass, index buffer, count, first). Its amount in a frame is what its draws add up to
// (indices times instances). A blink: the amount falls in a frame, and is back to what it was before one or two frames later,
// in a pass that was itself drawn meanwhile (a cascade or a cube face drawn every other frame is no blink). Standing still with
// a still camera there should be none.
//
// Nothing of Vulkan or of the replay here: keys, amounts and frames.
#pragma once
#include <algorithm>
#include <cstdint>
#include <unordered_map>
#include <vector>

namespace blink_watch {

inline uint64_t mix(uint64_t h, uint64_t v) {
    h ^= v + 0x9E3779B97F4A7C15ull + (h << 6) + (h >> 2);
    h *= 0xff51afd7ed558ccdull;
    return h ^ h >> 32;
}

struct Piece {
    uint64_t pass = 0, buffer = 0;
    int32_t count = 0, first = 0;
    uint32_t w = 0, h = 0;      // (the pass's target, for the log)
};
struct Blink {
    Piece piece;
    uint64_t times = 0;
    uint64_t absent = 0;        // (of them, the times the game's commands did not have the draw at all; the rest: it was there, for nothing)
};
/// What a run of frames came to
struct Tally {
    uint64_t frames = 0, pieces = 0, blinks = 0, absent = 0, blinking_frames = 0;
    void add(const Tally& o) { 
        frames += o.frames, pieces += o.pieces, blinks += o.blinks, absent += o.absent, blinking_frames += o.blinking_frames;
    }
};

class Watch {
public:
    /// A draw of the frame being made
    void draw(const Piece& p, uint64_t amount) {
        Entry& e = entries_[mix(mix(mix(p.pass, p.buffer), (uint64_t)(uint32_t)p.count << 32 | (uint32_t)p.first), 1)];
        if (!e.seen) e.p = p, e.seen = frame_, e.at = frame_;
        move(e);
        e.v[0] += amount, e.here |= 1;
        Pass& a = passes_[p.pass];
        if (a.at != frame_) shift(a.v, frame_ - a.at), a.at = frame_;
        a.v[0]++;
    }
    /// The frame's end. counted: it goes into the tally and the pieces' own counts (not in a transition). Returns its blinks
    uint64_t end_frame(bool counted) {
        uint64_t blinks = 0, absent = 0, live = 0;
        for (auto it = entries_.begin(); it != entries_.end();) {
            Entry& e = it->second;
            if (frame_ - e.at > 120) {
                it = entries_.erase(it);
                continue;
            }
            if (e.at == frame_) {
                live++;
                const int gap = gap_of(e);
                if (gap && passes_drawn(e, gap)) {
                    const bool gone = !(e.here & 2);   // (the frame before)
                    blinks++, absent += gone;
                    if (counted) e.times++, e.absent += gone;
                }
            }
            ++it;
        }
        if (counted) {
            tally_.frames++, tally_.pieces += live, tally_.blinks += blinks, tally_.absent += absent;
            tally_.blinking_frames += blinks != 0;
        }
        frame_++;
        return blinks;
    }
    /// The tally since the last take, and the pieces that blinked most in it (most first)
    Tally take(std::vector<Blink>& top, size_t n) {
        top.clear();
        for (auto& [k, e] : entries_)
            if (e.times) top.push_back({e.p, e.times, e.absent}), e.times = e.absent = 0;
        std::sort(top.begin(), top.end(), [](const Blink& a, const Blink& b) { return a.times > b.times; });
        different_ = top.size();
        if (top.size() > n) top.resize(n);
        const Tally t = tally_;
        tally_ = {};
        return t;
    }
    /// How many pieces blinked in the last take's run
    size_t different() const { return different_; }

private:
    struct Entry {
        Piece p;
        uint64_t seen = 0, at = 0, times = 0, absent = 0;
        uint32_t here = 0;      // (a bit a frame, the newest lowest: a draw of it was in the commands)
        uint64_t v[4]{};        // (its amounts in the frame it was last in and the three before that one)
    };
    struct Pass {
        uint64_t at = 0;
        uint64_t v[4]{};        // (its draws, as above)
    };
    static void shift(uint64_t* v, uint64_t by) {
        for (int i = 3; i >= 0; i--) v[i] = (uint64_t)i >= by ? v[i - by] : 0;
    }
    void move(Entry& e) {
        if (e.at == frame_) return;
        const uint64_t by = frame_ - e.at;
        shift(e.v, by);
        e.here = by < 32 ? e.here << by : 0;
        e.at = frame_;
    }
    /// The frames the piece was less for just now, 0: it did not blink
    static int gap_of(const Entry& e) {
        const uint64_t* v = e.v;
        if (!v[0]) return 0;
        if (v[1] < v[0] && v[2] == v[0]) return 1;
        if (v[1] < v[0] && v[2] < v[0] && v[3] == v[0]) return 2;
        return 0;
    }
    /// Its pass was drawn in those frames: with half its draws of this frame at least
    bool passes_drawn(const Entry& e, int gap) {
        const auto it = passes_.find(e.p.pass);
        if (it == passes_.end() || it->second.at != frame_) return false;
        const uint64_t* v = it->second.v;
        for (int i = 1; i <= gap; i++)
            if (!v[i] || v[i] * 2 < v[0]) return false;
        return true;
    }
    uint64_t frame_ = 1;
    std::unordered_map<uint64_t, Entry> entries_;
    std::unordered_map<uint64_t, Pass> passes_;
    Tally tally_;
    size_t different_ = 0;
};

// ---- The ways of running, tried in turn in one run ----
enum Mode : int {
    AsNow = 0,        // as the console runs without this
    AnswersEarly,     // the samples-passed reports read "visible" from their submit on, not from their replay
    InStep,           // the present waits until the GPU has done all that was handed over
    ReadsWait,        // every CPU read of GPU results waits for them (RX_VK_READBACK_EXACT=1, no late range)
    kModes
};
constexpr const char* kModeName[kModes] = {"as now", "answers early", "in step", "reads wait"};

/// The mode of a time, and whether the time is too near a change to count. Each lasts mode_ns; the first settle_ns of each half
/// (the host's A/B flips its switch at the halves) are the transition's
struct Turn {
    int mode = AsNow;
    int half = 0;
    bool settled = false;
    uint64_t round = 0;         // (the halves gone by)
};
constexpr Turn turn_at(int64_t since_ns, int64_t mode_ns, int64_t settle_ns) {
    if (since_ns < 0) return {};
    const int64_t half = mode_ns / 2;
    const uint64_t k = (uint64_t)(since_ns / half);
    return {(int)(k / 2 % kModes), (int)(k % 2), since_ns % half >= settle_ns, k};
}

} // namespace blink_watch
