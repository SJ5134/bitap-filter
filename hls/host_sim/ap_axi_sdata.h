// hls/host_sim/ap_axi_sdata.h -- the ap_axis struct, enough for Waveflow's streamutils_hls.h to
// compile on a host (the kernel's own ports are plain word streams). Host compile only.
#pragma once
#include <ap_int.h>
template <int D, int U, int TI, int TD> struct ap_axis {
    ap_uint<D> data;
    ap_uint<(D + 7) / 8> keep, strb;
    ap_uint<1> user, last, id, dest;
};
