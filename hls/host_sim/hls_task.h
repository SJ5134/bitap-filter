// hls/host_sim/hls_task.h -- a stand-in for Vitis' hls::task: each task is a detached thread that
// calls its body forever, which is what a free-running hls::task does. Streams and arrays of streams
// are passed by reference; pointers and scalars (the top's m_axi pointers) are copied, since the top
// function returns while its tasks keep running. Host compile only (see hls_stream.h).
#pragma once
#include <thread>
#include <tuple>
#include <type_traits>
#include <utility>
#include "hls_stream.h"

#define hls_thread_local static

namespace hls {
namespace host_sim {
template <class A>
using capture_t = std::conditional_t<std::is_pointer<std::remove_reference_t<A>>::value ||
                                         std::is_arithmetic<std::remove_reference_t<A>>::value,
                                     std::remove_cv_t<std::remove_reference_t<A>>, A>;
}

class task {
public:
    template <class F, class... Args> explicit task(F&& f, Args&&... args) {
        std::tuple<host_sim::capture_t<Args&&>...> a(std::forward<Args>(args)...);
        auto fn = f;
        std::thread([fn, a]() mutable {
            host_sim::in_task = true;
            for (;;) std::apply(fn, a);
        }).detach();
    }
    task(const task&) = delete;
    task& operator=(const task&) = delete;
};
}  // namespace hls
