// rtl/bitap_array.sv -- the linear Bitap systolic array: NUM_PE bitap_pe in a chain.
//
// Source: GenASM-N16 rtl/dc/dc_array.sv (github.com/Srijan1972/genasm-n16, commit ab84cfa).
// Changes for the Bitap filter:
//   - 128-bit vectors, NUM_PE = 8, one pass (PASSES = 1): in_pass, in_r, in_old, in_found,
//     in_ed and the out_* feedback ports for further passes are gone;
//   - the window mode (in_mode) is gone;
//   - the hit test runs on every token: in_last is removed from chk_last, and the array emits
//     one result per token (res_valid follows every valid token, not only the last one).
//
// Schedule: one reference base enters PE 0 per cycle, in the order i = n-1 .. 0. PE x computes
// level d = x, one cycle behind PE x-1, and forwards R[d] and oldR[d] to PE x+1 through its two
// registers. Bubbles (in_valid = 0) are allowed anywhere; nothing stalls.
//
// Result. LATENCY = NUM_PE + 1 cycles after a token enters (in_valid = 1 at a clock edge),
// res_valid is 1 for one cycle with the lowest level d <= in_dmax whose R[d] for that base has a
// 0 at bit m-1 (res_found, res_ed; res_ed = 0 when res_found = 0). The PEs test level d-1
// (bitap_pe.sv); the stage below tests the last PE's own level. Results leave in token order.
//
// Tests read R[d] of every (i, d) from the PEs' registers: g_pe[x].u_pe.r_q holds R[d] of the
// token in g_pe[x].u_pe's output registers (out_valid = 1), and old_q holds R[d] of the base
// before it (the start value for a pair's first token).

module bitap_array
  import bitap_pkg::*;
(
  input  logic             clk,
  input  logic             rst_n,      // asynchronous, active low (valid flags only)
  // token in (PE 0); see bitap_pe.sv for the fields
  input  logic             in_valid,
  input  logic             in_first,
  input  logic [D_W-1:0]   in_dmax,
  input  logic [MSB_W-1:0] in_msb,
  input  bv_t              in_pm,
  // result, one per token, LATENCY cycles later
  output logic             res_valid,
  output logic             res_found,
  output logic [D_W-1:0]   res_ed
);

  localparam int LATENCY = NUM_PE + 1;

`ifndef SYNTHESIS
  initial begin
    if (NUM_PE < 1 || (1 << $clog2(NUM_PE)) != NUM_PE)
      $fatal(1, "bitap_array %m: NUM_PE = %0d must be a power of two", NUM_PE);
    if (NUM_PE != K_MAX + 1)
      $fatal(1, "bitap_array %m: NUM_PE = %0d must be K_MAX + 1 (one pass)", NUM_PE);
  end
`endif

  // ---------------------------------------------------------------- the chain
  // Index x = the input of PE x; index NUM_PE = the output of the last PE.
  logic             c_valid [NUM_PE + 1];
  logic             c_act   [NUM_PE + 1];
  logic             c_act1  [NUM_PE + 1];
  logic             c_first [NUM_PE + 1];
  logic [D_W-1:0]   c_dmax  [NUM_PE + 1];
  logic [MSB_W-1:0] c_msb   [NUM_PE + 1];
  bv_t              c_pm    [NUM_PE + 1];
  bv_t              c_r     [NUM_PE + 1];
  bv_t              c_old   [NUM_PE + 1];
  logic             c_found [NUM_PE + 1];
  logic [D_W-1:0]   c_ed    [NUM_PE + 1];

  // Which levels to compute, for PE 0 (the PEs pass it on, one PE ahead: bitap_pe.sv).
  assign c_valid[0] = in_valid;
  assign c_act[0]   = in_valid;                       // level 0 is always computed
  assign c_act1[0]  = in_valid && (in_dmax >= 1);
  assign c_first[0] = in_first;
  assign c_dmax[0]  = in_dmax;
  assign c_msb[0]   = in_msb;
  assign c_pm[0]    = in_pm;
  assign c_r[0]     = '0;                             // PE 0 has no level below it
  assign c_old[0]   = '0;
  assign c_found[0] = 1'b0;
  assign c_ed[0]    = '0;

  for (genvar x = 0; x < NUM_PE; x++) begin : g_pe
    bitap_pe #(.X(x)) u_pe (
      .clk      (clk),
      .rst_n    (rst_n),
      .in_valid (c_valid[x]),
      .in_act   (c_act[x]),
      .in_act1  (c_act1[x]),
      .in_first (c_first[x]),
      .in_dmax  (c_dmax[x]),
      .in_msb   (c_msb[x]),
      .in_pm    (c_pm[x]),
      .in_r     (c_r[x]),
      .in_old   (c_old[x]),
      .in_found (c_found[x]),
      .in_ed    (c_ed[x]),
      .out_valid(c_valid[x + 1]),
      .out_act  (c_act[x + 1]),
      .out_act1 (c_act1[x + 1]),
      .out_first(c_first[x + 1]),
      .out_dmax (c_dmax[x + 1]),
      .out_msb  (c_msb[x + 1]),
      .out_pm   (c_pm[x + 1]),
      .out_r    (c_r[x + 1]),
      .out_old  (c_old[x + 1]),
      .out_found(c_found[x + 1]),
      .out_ed   (c_ed[x + 1])
    );
  end

  // ---------------------------------------------------------------- hit test of the last PE's level
  localparam logic [D_W-1:0] D_LAST = D_W'(NUM_PE - 1);

  logic chk_last;
  assign chk_last = c_valid[NUM_PE] && (D_LAST <= c_dmax[NUM_PE]) && !c_r[NUM_PE][c_msb[NUM_PE]];

  logic           res_valid_q, res_found_q;
  logic [D_W-1:0] res_ed_q;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) res_valid_q <= 1'b0;
    else        res_valid_q <= c_valid[NUM_PE];
  end

  always_ff @(posedge clk) begin
    if (c_valid[NUM_PE]) begin
      res_found_q <= c_found[NUM_PE] | chk_last;
      res_ed_q    <= c_found[NUM_PE] ? c_ed[NUM_PE] : (chk_last ? D_LAST : '0);
    end
  end

  assign res_valid = res_valid_q;
  assign res_found = res_found_q;
  assign res_ed    = res_ed_q;

endmodule
