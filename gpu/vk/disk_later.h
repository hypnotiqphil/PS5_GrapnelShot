// SPDX-License-Identifier: GPL-3.0-or-later
// (Grapnel Shot Next, 2026-12-21) The renderer's small lists written by a thread of their own (RX_VK_DISK_LATER).
//
// The pipeline notes, the pipeline state list, the compute lists and the list of drawn textures are each added to and flushed by
// the thread that met the new entry: the one replaying the game's frames. On a PC that is microseconds. On the PS5 a write that
// reaches the disk returns on a tick of 0.96 s (host/posix/ps5_trail_queue.h): walking into new parts of a scene stood still for
// 0.25 to 0.85 s at each new pipeline, and for 0.5 to 3.4 s at the 300th frame after a new texture (its list is written whole:
// a file made, closed, the old one removed, the new one renamed). Now the entry is copied and this thread writes it.
//
// One thread, in the order asked: a list's records stay in order and a whole write never passes a later one. What is still queued
// when the title is killed is lost, as entries met a moment later would be: the next run meets them again. drain() waits.
//
// Nothing of Vulkan or of the lists here: closures and their names.
#pragma once
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <functional>
#include <mutex>
#include <thread>
#include <utility>

namespace disk_later {

struct Counts {
    uint64_t writes = 0, slow = 0, most_waiting = 0;
    int64_t ns = 0, longest_ns = 0;
};

class Writer {
public:
    /// begin: run first on the thread. told: a write of slow_ms or more, its name and its ms (on the thread, no lock held)
    explicit Writer(std::function<void()> begin = {}, std::function<void(const char*, int64_t)> told = {}, int64_t slow_ms = 100)
        : begin_(std::move(begin)), told_(std::move(told)), slow_ms_(slow_ms) {}
    /// Everything queued is written, then the thread ends (a test's writer; the renderer's own is never destroyed)
    ~Writer() {
        {
            std::lock_guard lk(mu_);
            stop_ = true;
        }
        more_.notify_all();
        if (thread_.joinable()) thread_.join();
    }
    Writer(const Writer&) = delete;
    Writer& operator=(const Writer&) = delete;

    /// write queued; what: a string that outlives it. With no thread to be had it is run here, as before
    void post(const char* what, std::function<void()> write) {
        {
            std::unique_lock lk(mu_);
            if (!started_ && !refused_) {
                try {
                    thread_ = std::thread([this] { run(); });
                    started_ = true;
                } catch (const std::exception&) {
                    refused_ = true;
                }
            }
            if (started_) {
                queue_.push_back({what, std::move(write)});
                if (queue_.size() > n_.most_waiting) n_.most_waiting = queue_.size();
                lk.unlock();
                more_.notify_one();
                return;
            }
        }
        write();
    }
    /// Waits until everything queued so far and since is written, at most ms (negative: for as long as it takes). false: not all
    bool drain(int64_t ms = -1) {
        std::unique_lock lk(mu_);
        const auto done = [this] { return queue_.empty() && !writing_; };
        if (ms < 0) return idle_.wait(lk, done), true;
        return idle_.wait_for(lk, std::chrono::milliseconds(ms), done);
    }
    Counts counts() {
        std::lock_guard lk(mu_);
        return n_;
    }

private:
    struct Item { const char* what; std::function<void()> write; };
    void run() {
        if (begin_) begin_();
        std::unique_lock lk(mu_);
        for (;;) {
            more_.wait(lk, [this] { return stop_ || !queue_.empty(); });
            if (queue_.empty()) return;
            Item item = std::move(queue_.front());
            queue_.pop_front();
            writing_ = true;
            lk.unlock();
            const auto t0 = std::chrono::steady_clock::now();
            try {
                item.write();
            } catch (const std::exception&) {   // (out of memory: this entry is met again in the next run)
            }
            item.write = nullptr;
            const int64_t ns = std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - t0).count();
            const bool slow = ns >= slow_ms_ * 1000000;
            if (slow && told_) told_(item.what, ns / 1000000);
            lk.lock();
            writing_ = false;
            n_.writes++, n_.ns += ns, n_.slow += slow;
            if (ns > n_.longest_ns) n_.longest_ns = ns;
            if (queue_.empty()) idle_.notify_all();
        }
    }
    std::mutex mu_;
    std::condition_variable more_, idle_;
    std::deque<Item> queue_;
    std::thread thread_;
    std::function<void()> begin_;
    std::function<void(const char*, int64_t)> told_;
    int64_t slow_ms_;
    Counts n_;
    bool started_ = false, refused_ = false, stop_ = false, writing_ = false;
};

}   // namespace disk_later
