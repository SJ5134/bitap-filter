// hls/host_sim/hls_stream.h -- a thread-safe stand-in for Vitis' hls::stream, for compiling the
// kernel's C simulation with a plain g++ (no Vitis). NOT Vitis csim: it says nothing about timing,
// synthesis or the RTL; Vitis csim, synthesis and XSI on the ecs server are the real checks.
//
// What it adds over a plain queue:
//   - hls::stream<T, D> with D > 0 blocks a writer while D elements are queued, like the hardware
//     FIFO of that depth, so a FIFO depth that could deadlock the task network deadlocks here too
//     (Vitis csim's streams are unbounded and would not show it);
//   - a read or write outside the task threads (the testbench) that waits longer than
//     BITAP_SIM_TIMEOUT seconds (default 60) aborts with a message: a deadlock or a lost response.
#pragma once
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <mutex>
#include <string>

namespace hls {
namespace host_sim {
inline thread_local bool in_task = false;
inline double timeout_s() {
    static double t = [] { const char* e = std::getenv("BITAP_SIM_TIMEOUT"); return e ? std::atof(e) : 60.0; }();
    return t;
}
[[noreturn]] inline void timed_out(const char* what, const std::string& name) {
    std::fprintf(stderr, "HOST_SIM: stream %s timed out after %.0f s on '%s' (deadlock or lost message)\n",
                 what, timeout_s(), name.c_str());
    std::fflush(stderr);
    std::_Exit(3);
}
}  // namespace host_sim

template <class T, int D = 0> class stream;

template <class T> class stream<T, 0> {
public:
    stream() {}
    explicit stream(const char* name) : name_(name) {}
    stream(const stream&) = delete;
    stream& operator=(const stream&) = delete;

    void write(const T& v) {
        std::unique_lock<std::mutex> l(mu_);
        if (cap_) wait(l, [&] { return q_.size() < cap_; }, "write");
        q_.push_back(v);
        cv_.notify_all();
    }
    T read() {
        std::unique_lock<std::mutex> l(mu_);
        wait(l, [&] { return !q_.empty(); }, "read");
        T v = q_.front();
        q_.pop_front();
        cv_.notify_all();
        return v;
    }
    void read(T& v) { v = read(); }
    bool read_nb(T& v) {
        std::lock_guard<std::mutex> l(mu_);
        if (q_.empty()) return false;
        v = q_.front();
        q_.pop_front();
        cv_.notify_all();
        return true;
    }
    bool write_nb(const T& v) {
        std::lock_guard<std::mutex> l(mu_);
        if (cap_ && q_.size() >= cap_) return false;
        q_.push_back(v);
        cv_.notify_all();
        return true;
    }
    bool empty() { std::lock_guard<std::mutex> l(mu_); return q_.empty(); }
    bool full() { std::lock_guard<std::mutex> l(mu_); return cap_ && q_.size() >= cap_; }
    size_t size() { std::lock_guard<std::mutex> l(mu_); return q_.size(); }
    stream& operator<<(const T& v) { write(v); return *this; }
    stream& operator>>(T& v) { v = read(); return *this; }

protected:
    template <class P> void wait(std::unique_lock<std::mutex>& l, P ok, const char* what) {
        if (host_sim::in_task) { cv_.wait(l, ok); return; }
        if (!cv_.wait_for(l, std::chrono::duration<double>(host_sim::timeout_s()), ok))
            host_sim::timed_out(what, name_);
    }
    std::deque<T> q_;
    std::mutex mu_;
    std::condition_variable cv_;
    size_t cap_ = 0;
    std::string name_ = "?";
};

template <class T, int D> class stream : public stream<T, 0> {
public:
    stream() { this->cap_ = D; }
    explicit stream(const char* name) : stream<T, 0>(name) { this->cap_ = D; }
};
}  // namespace hls
