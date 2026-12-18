// rtl/bitap_pkg.sv -- parameters and the lane's message layouts for the Bitap RTL lane.
//
// Source: GenASM-N16 rtl/pkg/genasm_pkg.sv (github.com/Srijan1972/genasm-n16, commit ab84cfa),
// cut down to what the Bitap filter's systolic lane needs:
//   - WORD = 128 (was 64): the read is up to 128 bases;
//   - NUM_PE = 8 (was 64) and PASSES = 1: K <= 7, so one pass over 8 PEs computes every level;
//   - the window mode, the SRAM, stream, SPI and traceback definitions are gone.
//
// The two message layouts below are the lane's ports (plans/execution_plan.md, "Interfaces").
// Fields are packed LSB-first in the order listed, which is the layout Waveflow's pack_to_uint()
// gives a DataList with its elements declared in that order, so schema/bitap_schema.py can
// declare the same messages and the HLS side packs them identically.
//
//   Step token (sequencer -> lane), TOK_W = 147 bits
//     [127:0]   pm     PM[ref[i]]: bit m-1-j is 0 if read[j] == ref[i]; bits >= m are 0
//     [134:128] i      reference index, n-1 down to 0
//     [135]     first  first token of a pair (i = n-1)
//     [136]     last   last token of a pair (i = 0)
//     [143:137] msb    m - 1: the bit tested for a hit
//     [146:144] dmax   min(K, m - 1): the highest level the lane computes (the level-m rule)
//
//   Hit word (lane -> tracker), HIT_W = 12 bits
//     [6:0]     i      the token's i
//     [7]       found  some level d <= dmax has a 0 at bit m-1 for this base
//     [10:8]    d      the smallest such level; 0 when found = 0
//     [11]      last   the token's last

package bitap_pkg;

  // ---------------------------------------------------------------- algorithm
  localparam int WORD   = 128;  // state vector width: the longest read
  localparam int NUM_PE = 8;    // PEs in the array: PE x computes level d = x
  localparam int PASSES = 1;    // one pass: K_MAX + 1 = NUM_PE levels
  localparam int K_MAX  = 7;    // largest threshold
  localparam int BASE_W = 2;    // bits per base

  localparam int D_W   = 3;     // $clog2(NUM_PE): a level number
  localparam int MSB_W = 7;     // $clog2(WORD): a bit index in a state vector
  localparam int I_W   = 7;     // a reference index, 0 .. 127

  // ---------------------------------------------------------------- step token layout
  localparam int TOK_PM_LSB    = 0;
  localparam int TOK_I_LSB     = 128;
  localparam int TOK_FIRST_BIT = 135;
  localparam int TOK_LAST_BIT  = 136;
  localparam int TOK_MSB_LSB   = 137;
  localparam int TOK_DMAX_LSB  = 144;
  localparam int TOK_W         = 147;

  // ---------------------------------------------------------------- hit word layout
  localparam int HIT_I_LSB     = 0;
  localparam int HIT_FOUND_BIT = 7;
  localparam int HIT_D_LSB     = 8;
  localparam int HIT_LAST_BIT  = 11;
  localparam int HIT_W         = 12;

  // ---------------------------------------------------------------- types
  typedef logic [WORD-1:0] bv_t;

  // Base encoding: the same as the initial plan's packing and GenASM-N16's.
  typedef enum logic [BASE_W-1:0] {
    BASE_A = 2'b00,
    BASE_C = 2'b01,
    BASE_G = 2'b10,
    BASE_T = 2'b11
  } base_t;

endpackage
