// hls/host_sim/hls_fence.h -- hls::fence for a host compile: a no-op. In this model a write to the
// memory array is complete when the statement returns, so the write mover's echo cannot overtake
// its writes. Host compile only (see hls_stream.h).
#pragma once
#include <initializer_list>
#include "hls_stream.h"
namespace hls {
struct fence_arg {
    template <class T> fence_arg(T&) {}
    template <class T> fence_arg(T*) {}
};
inline void fence(std::initializer_list<fence_arg>, std::initializer_list<fence_arg>) {}
}  // namespace hls
