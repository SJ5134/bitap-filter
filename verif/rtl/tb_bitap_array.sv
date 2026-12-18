// verif/rtl/tb_bitap_array.sv -- unit test of rtl/bitap_pe.sv and rtl/bitap_array.sv against the
// golden model, state vector by state vector.
//
// Adapted from GenASM-N16 verif/unit/dc_array/tb_dc_array.sv (Lixuan Xu;
// github.com/Srijan1972/genasm-n16, commit ab84cfa): the same per-PE monitors on r_q/old_q, the
// same scoreboard keyed by (pair, i, d), the same random bubbles. What changes: one array
// (NUM_PE = 8, one pass, no feedback for later passes), this project's vectors, and a result per
// token instead of one per task.
//
// For every reference base i and every level d <= dmax = min(K, m-1), R[d] and oldR[d] in PE d's
// registers (g_pe[d].u_pe.r_q, .old_q, while its out_valid is 1) are compared with rdump.txt on
// bits m-1:0; a value for a level above dmax, a value reported twice and a value never reported
// are errors. The array's result for every token (res_found, res_ed) must match the hit word's
// found and d fields.
//
// Tokens are sent with random bubbles between them (about one cycle in ten; +BUBBLE_PCT=<n> to
// change, 0 for none), and a bubble's fields are random: nothing may depend on their spacing.
//
//   +VEC=<dir>   the vector set: <dir>/tokens.hex and <dir>/rdump.txt

module tb;
  timeunit 1ns;
  timeprecision 1ps;

  import bitap_pkg::*;
  import bitap_tb_pkg::*;

  logic clk = 1'b0;
  always #5 clk = ~clk;
  logic rst_n = 1'b0;

  logic             in_valid = 1'b0, in_first = 1'b0;
  logic [D_W-1:0]   in_dmax = '0;
  logic [MSB_W-1:0] in_msb = '0;
  bv_t              in_pm = '0;
  wire              res_valid, res_found;
  wire  [D_W-1:0]   res_ed;

  bitap_array dut (
    .clk      (clk),
    .rst_n    (rst_n),
    .in_valid (in_valid),
    .in_first (in_first),
    .in_dmax  (in_dmax),
    .in_msb   (in_msb),
    .in_pm    (in_pm),
    .res_valid(res_valid),
    .res_found(res_found),
    .res_ed   (res_ed)
  );

  lane_vectors v;
  bit          loaded = 0;
  int unsigned n_values = 0, n_results = 0, n_bubbles = 0;
  int          bubble_pct = 10;

  // ---------------------------------------------------------------- monitors, one per PE
  // The registers hold the token PE x forwarded at the last edge: base i, level d = x. A PE counts
  // pairs by their first token, and tokens from there, to know (pair, i).
  for (genvar x = 0; x < NUM_PE; x++) begin : g_mon
    int pair = -1, idx = 0;
    always @(posedge clk) begin
      if (rst_n && loaded && dut.g_pe[x].u_pe.out_valid === 1'b1) begin
        if (dut.g_pe[x].u_pe.out_first === 1'b1) begin
          pair++;
          idx = 0;
        end
        if (pair < 0) begin
          tb_error($sformatf("PE %0d: a token before any first token", x));
        end else if (x <= v.pdmax[pair]) begin
          v.check_r_old(pair, v.pn[pair] - 1 - idx, x, dut.g_pe[x].u_pe.r_q, dut.g_pe[x].u_pe.old_q);
          n_values++;
        end
        idx++;
      end
    end
  end

  // ---------------------------------------------------------------- results, one per token
  always @(posedge clk) begin
    if (rst_n && loaded && res_valid === 1'b1) begin
      logic [HIT_W-1:0] w = '0;
      w[HIT_FOUND_BIT]     = res_found;
      w[HIT_D_LSB +: D_W]  = res_ed;
      v.check_hit(n_results, w, 1);
      n_results++;
    end
  end

  // ---------------------------------------------------------------- driver
  task automatic send_all();
    foreach (v.tok[k]) begin
      tok_t t = v.tok[k];
      while ($urandom_range(99) < bubble_pct) begin
        @(posedge clk);
        in_valid <= 1'b0;
        in_pm    <= {$urandom(), $urandom(), $urandom(), $urandom()};   // a bubble's fields must not matter
        in_first <= 1'($urandom());
        in_dmax  <= D_W'($urandom());
        in_msb   <= MSB_W'($urandom());
        n_bubbles++;
      end
      @(posedge clk);
      in_valid <= 1'b1;
      in_first <= t[TOK_FIRST_BIT];
      in_dmax  <= t[TOK_DMAX_LSB +: D_W];
      in_msb   <= t[TOK_MSB_LSB +: MSB_W];
      in_pm    <= t[TOK_PM_LSB +: WORD];
    end
    @(posedge clk);
    in_valid <= 1'b0;
  endtask

  initial begin
    string dir;
    v = new();
    if (!$value$plusargs("VEC=%s", dir)) dir = "build/vectors/corner";
    void'($value$plusargs("BUBBLE_PCT=%d", bubble_pct));
    if (!v.load(dir)) tb_finish();
    loaded = 1;
    repeat (3) @(posedge clk);
    rst_n = 1'b1;
    repeat (2) @(posedge clk);
    send_all();
    repeat (NUM_PE + 8) @(posedge clk);
    v.report();
    check_true("every token produced one result", n_results == v.n_tokens());
    $display("bitap_array: %0d pairs, %0d tokens, %0d bubbles, %0d (i, d) values and %0d results compared",
             v.n_pairs, v.n_tokens(), n_bubbles, n_values, n_results);
    tb_finish();
  end

  initial tb_watchdog(1s);

endmodule
