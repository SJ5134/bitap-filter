// rtl/bitap_pe.sv -- one processing element of the Bitap systolic array (bitap_array).
//
// Source: GenASM-N16 rtl/dc/dc_pe.sv (github.com/Srijan1972/genasm-n16, commit ab84cfa).
// Changes for the Bitap filter:
//   - 128-bit state vectors (bitap_pkg::WORD) and 7-bit msb;
//   - one pass only (PASSES = 1): the level is the constant d = X, so in_pass and the multi-pass
//     level arithmetic are gone;
//   - the window mode is gone: the start value is always the filter's, all ones << d;
//   - the hit test runs on every token, not only on the last one (in_last removed from chk), so
//     the array reports the best level of every reference base; in_last is no longer needed here
//     and is not carried (bitap_lane carries it alongside the array, with i).
//
// PE X computes error level d = X for one reference base per token, on 128-bit words, with
// nothing masked above bit m-1 (bits >= m never reach bit m-1: every term shifts left):
//
//   d = 0:   R[0] = (oldR[0] << 1) | PM
//   d > 0:   R[d] = oldR[d-1] & (oldR[d-1] << 1) & (R[d-1] << 1) & ((oldR[d] << 1) | PM)
//
// where oldR[x] is R[x] of the previous base (i+1). The PE before this one supplies R[d-1] of
// this base (in_r) and of the previous one (in_old) from its two registers r_q and old_q, so
// level d works one cycle behind level d-1.
//
// Tokens. A token is one reference base i travelling down the array with its mask PM[ref[i]]
// and the pair's constants. There is no stall: in_valid = 0 is a bubble and changes nothing. The
// first token of a pair (in_first, i = n-1) takes the start value of level d as its oldR[d]
// instead of r_q, so R and oldR need no reset.
//
// Levels above in_dmax are not computed (r_q and old_q hold); the mask is only forwarded while
// the next level is computed. Whether this PE and the next compute is decided one PE ahead and
// arrives as in_act / in_act1 (registers of the previous PE), so the enable of the 128 R
// registers comes straight from a register.
//
// Hit detection. On every token the PE tests level d-1, whose R[d-1] for this base is in_r: a 0
// at bit m-1 (in_msb) is a hit. found/ed travel with the token, so the first hit, the lowest
// level, wins. Level d-1 is tested here rather than level d in the PE before, so the 128:1 bit
// select starts at a register. bitap_array tests the last PE's level after the array.

module bitap_pe
  import bitap_pkg::*;
#(
  parameter int X = 0                   // position in the array = the level, 0 .. NUM_PE-1
) (
  input  logic             clk,
  input  logic             rst_n,       // asynchronous, active low; resets the valid flags only
  // token in, from the previous PE
  input  logic             in_valid,
  input  logic             in_act,      // compute this level: in_valid && d <= in_dmax
  input  logic             in_act1,     // the next PE computes: in_valid && d+1 <= in_dmax
  input  logic             in_first,    // first token of the pair: i = n-1
  input  logic [D_W-1:0]   in_dmax,     // highest level to compute
  input  logic [MSB_W-1:0] in_msb,      // m - 1: the bit tested for a hit
  input  bv_t              in_pm,       // PM[ref[i]]
  input  bv_t              in_r,        // R[d-1] of base i
  input  bv_t              in_old,      // R[d-1] of base i+1 (start value of d-1 if in_first)
  input  logic             in_found,    // a level below d-1 hit for this base
  input  logic [D_W-1:0]   in_ed,       // that level
  // token out, to the next PE
  output logic             out_valid,
  output logic             out_act,
  output logic             out_act1,
  output logic             out_first,
  output logic [D_W-1:0]   out_dmax,
  output logic [MSB_W-1:0] out_msb,
  output bv_t              out_pm,
  output bv_t              out_r,       // R[d] of base i
  output bv_t              out_old,     // R[d] of base i+1
  output logic             out_found,
  output logic [D_W-1:0]   out_ed
);

  // ---------------------------------------------------------------- level of this PE
  localparam int D = X;

  logic active;       // compute level d for this token
  logic next_active;  // the next PE computes level d+1 (forward the mask)
  logic act2;         // the PE after the next computes level d+2
  assign active      = in_act;
  assign next_active = in_act1;
  assign act2        = in_valid && (D + 2 <= int'(in_dmax));

  // ---------------------------------------------------------------- start value
  // All ones << d (the filter's; the golden model's (ONES << d) & ONES on bits m-1:0).
  localparam bv_t START = {WORD{1'b1}} << D;

  // ---------------------------------------------------------------- R[d]
  bv_t r_q, old_q;
  bv_t own_old, mvec, dsi, r_new;

  assign own_old = in_first ? START : r_q;                  // oldR[d]
  assign mvec    = (own_old << 1) | in_pm;                  // M
  if (D == 0) begin : g_level0
    assign dsi = '1;
  end else begin : g_level_d
    assign dsi = in_old & (in_old << 1) & (in_r << 1);      // D & S & I
  end
  assign r_new = dsi & mvec;

  always_ff @(posedge clk) begin
    if (active) begin
      r_q   <= r_new;
      old_q <= own_old;
    end
  end

  // ---------------------------------------------------------------- hit test of level d-1
  logic chk;
  if (D == 0) begin : g_chk0
    assign chk = 1'b0;
  end else begin : g_chk_d
    assign chk = in_valid && (D_W'(D - 1) <= in_dmax) && !in_r[in_msb];
  end

  // ---------------------------------------------------------------- token registers
  logic             valid_q, act_q, act1_q, first_q, found_q;
  logic [D_W-1:0]   dmax_q, ed_q;
  logic [MSB_W-1:0] msb_q;
  bv_t              pm_q;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      valid_q <= 1'b0;
      act_q   <= 1'b0;
      act1_q  <= 1'b0;
    end else begin
      valid_q <= in_valid;
      act_q   <= in_act1;
      act1_q  <= act2;
    end
  end

  always_ff @(posedge clk) begin
    if (in_valid) begin
      first_q <= in_first;
      dmax_q  <= in_dmax;
      msb_q   <= in_msb;
      found_q <= in_found | chk;
      ed_q    <= in_found ? in_ed : D_W'(D - 1);
    end
    if (next_active) pm_q <= in_pm;
  end

  assign out_valid = valid_q;
  assign out_act   = act_q;
  assign out_act1  = act1_q;
  assign out_first = first_q;
  assign out_dmax  = dmax_q;
  assign out_msb   = msb_q;
  assign out_pm    = pm_q;
  assign out_r     = r_q;
  assign out_old   = old_q;
  assign out_found = found_q;
  assign out_ed    = ed_q;

endmodule
