// board/bringup/bitap_bringup.h -- the bring-up kernel's constants and messages.
#ifndef BITAP_BRINGUP_H
#define BITAP_BRINGUP_H

#include <ap_int.h>
#include <hls_stream.h>
#include "bitap_cmd.h"
#include "bitap_resp.h"
#include "m_r_cmd.h"
#include "m_w_cmd.h"
#include "mem_complete.h"

static const int MEM_DW = 32;
static const int PAIR_WORDS = 16;

typedef ap_uint<MEM_DW> word_t;

void bitap_bringup(hls::stream<word_t>& s_cmd, const word_t* m_rd, word_t* m_wr,
                   hls::stream<word_t>& s_done);

#endif
