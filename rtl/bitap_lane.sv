// rtl/bitap_lane.sv -- one Bitap lane: the systolic array behind FIFO-style ports.
//
// Written for the Bitap filter (not from GenASM-N16; the array inside is, see bitap_array.sv).
//
// Ports are those of Vitis HLS FIFOs (ap_fifo), so the lane drops into an HLS design as an RTL
// blackbox on two hls::stream arguments (hls/lane_rtl/bitap_lane_rtl.json):
//   tok_*   the read side of the step-token FIFO: tok_dout is the head while tok_empty_n = 1
//           (show-ahead), and tok_read = 1 pops it at the clock edge;
//   hit_*   the write side of the hit-word FIFO: hit_write = 1 pushes hit_din at the clock edge,
//           and is only raised while hit_full_n = 1;
//   ap_ce   the blackbox clock enable Vitis requires (it ties it to 1): while it is low the lane
//           makes no handshake on either FIFO; tokens already inside still drain into the output
//           FIFO, which the credit count always has room for.
// Message layouts: bitap_pkg.sv.
//
// One hit word per token, in token order. Without backpressure the lane takes a token every cycle
// and writes its hit word LATENCY = NUM_PE + 3 = 11 cycles after the cycle it read the token:
//   read (t) -> token register (t+1) -> array, NUM_PE + 1 cycles -> result (t+10)
//   -> output FIFO -> hit_write (t+11).
//
// Flow control. The array never stalls, so a token may only enter if its hit word will have
// somewhere to go. The lane counts the tokens it has read and not yet written out (occ: in the
// token register, in the array, and in the output FIFO) and reads only while occ < OUT_DEPTH, the
// output FIFO's depth. The FIFO therefore never overflows, whatever hit_full_n does, and with
// OUT_DEPTH > LATENCY an unstalled lane runs at one token per cycle.
//
// i and last are not needed by the array; they travel alongside it in a delay line of the
// array's latency and rejoin the result there.

module bitap_lane
  import bitap_pkg::*;
#(
  parameter int OUT_DEPTH = 16            // output FIFO entries; > LATENCY for full throughput
) (
  input  logic             ap_clk,
  input  logic             ap_rst,        // synchronous, active high (the HLS design's reset)
  input  logic             ap_ce,         // clock enable of the handshakes (Vitis ties it to 1)
  // step tokens in
  input  logic [TOK_W-1:0] tok_dout,
  input  logic             tok_empty_n,
  output logic             tok_read,
  // hit words out
  output logic [HIT_W-1:0] hit_din,
  input  logic             hit_full_n,
  output logic             hit_write
);

  localparam int ARRAY_LAT = NUM_PE + 1;
  localparam int LATENCY   = ARRAY_LAT + 2;
  localparam int OCC_W     = $clog2(OUT_DEPTH + 1);
  localparam int PTR_W     = $clog2(OUT_DEPTH);

`ifndef SYNTHESIS
  initial begin
    if (OUT_DEPTH <= LATENCY)
      $warning("bitap_lane %m: OUT_DEPTH = %0d <= LATENCY = %0d: the lane cannot run at one token per cycle",
               OUT_DEPTH, LATENCY);
    if ((1 << PTR_W) != OUT_DEPTH)
      $fatal(1, "bitap_lane %m: OUT_DEPTH = %0d must be a power of two", OUT_DEPTH);
  end
`endif

  // ---------------------------------------------------------------- credit
  logic [OCC_W-1:0] occ;                  // tokens read and not yet written out
  logic             rd_ok;
  assign rd_ok     = (occ < OCC_W'(OUT_DEPTH));
  assign tok_read  = ap_ce && tok_empty_n && rd_ok;

  // ---------------------------------------------------------------- token register
  logic             t_valid;
  logic [TOK_W-1:0] t_q;

  always_ff @(posedge ap_clk) begin
    if (ap_rst) t_valid <= 1'b0;
    else        t_valid <= tok_read;
    if (tok_read) t_q <= tok_dout;
  end

  // ---------------------------------------------------------------- the array
  logic           res_valid, res_found;
  logic [D_W-1:0] res_ed;

  bitap_array u_array (
    .clk      (ap_clk),
    .rst_n    (!ap_rst),
    .in_valid (t_valid),
    .in_first (t_q[TOK_FIRST_BIT]),
    .in_dmax  (t_q[TOK_DMAX_LSB +: D_W]),
    .in_msb   (t_q[TOK_MSB_LSB +: MSB_W]),
    .in_pm    (t_q[TOK_PM_LSB +: WORD]),
    .res_valid(res_valid),
    .res_found(res_found),
    .res_ed   (res_ed)
  );

  // ---------------------------------------------------------------- i and last, alongside
  logic             tag_v    [ARRAY_LAT];
  logic [I_W-1:0]   tag_i    [ARRAY_LAT];
  logic             tag_last [ARRAY_LAT];

  always_ff @(posedge ap_clk) begin
    if (ap_rst) begin
      for (int s = 0; s < ARRAY_LAT; s++) tag_v[s] <= 1'b0;
    end else begin
      tag_v[0] <= t_valid;
      for (int s = 1; s < ARRAY_LAT; s++) tag_v[s] <= tag_v[s-1];
    end
    tag_i[0]    <= t_q[TOK_I_LSB +: I_W];
    tag_last[0] <= t_q[TOK_LAST_BIT];
    for (int s = 1; s < ARRAY_LAT; s++) begin
      tag_i[s]    <= tag_i[s-1];
      tag_last[s] <= tag_last[s-1];
    end
  end

`ifndef SYNTHESIS
  always @(posedge ap_clk) begin
    if (!ap_rst && (res_valid !== tag_v[ARRAY_LAT-1]))
      $error("bitap_lane %m: the array's result and the i/last delay line are out of step");
  end
`endif

  logic [HIT_W-1:0] res_word;
  always_comb begin
    res_word                         = '0;
    res_word[HIT_I_LSB +: I_W]       = tag_i[ARRAY_LAT-1];
    res_word[HIT_FOUND_BIT]          = res_found;
    res_word[HIT_D_LSB +: D_W]       = res_ed;
    res_word[HIT_LAST_BIT]           = tag_last[ARRAY_LAT-1];
  end

  // ---------------------------------------------------------------- output FIFO (show-ahead)
  logic [HIT_W-1:0] fifo_mem [OUT_DEPTH];
  logic [PTR_W-1:0] wptr, rptr;
  logic [OCC_W-1:0] fcount;
  logic             push, pop;

  assign push      = res_valid;
  assign pop       = ap_ce && (fcount != '0) && hit_full_n;
  assign hit_write = pop;
  assign hit_din   = fifo_mem[rptr];

  always_ff @(posedge ap_clk) begin
    if (push) fifo_mem[wptr] <= res_word;
    if (ap_rst) begin
      wptr   <= '0;
      rptr   <= '0;
      fcount <= '0;
      occ    <= '0;
    end else begin
      if (push) wptr <= wptr + 1'b1;
      if (pop)  rptr <= rptr + 1'b1;
      fcount <= fcount + OCC_W'(push) - OCC_W'(pop);
      occ    <= occ + OCC_W'(tok_read) - OCC_W'(pop);
    end
  end

`ifndef SYNTHESIS
  always @(posedge ap_clk) begin
    if (!ap_rst && push && !pop && fcount == OCC_W'(OUT_DEPTH))
      $error("bitap_lane %m: output FIFO overflow");
  end
`endif

endmodule
