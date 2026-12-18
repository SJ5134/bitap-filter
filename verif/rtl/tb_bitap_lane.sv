// verif/rtl/tb_bitap_lane.sv -- unit test of rtl/bitap_lane.sv: hit words, flow control, latency.
//
// The lane sits between two models of Vitis HLS FIFOs: a show-ahead read side on tok_* (the
// step tokens of a vector set) and a write side on hit_* (the hit words). Every hit word must
// match rdump.txt, in token order, with exactly one per token. The whole set is played once per
// mode:
//
//   full        no input bubbles, never full: the lane must read a token every cycle the input
//               has one, and write each hit word exactly LATENCY = 11 cycles after reading its
//               token (the fixed latency the HLS side may count on, <= 12)
//   bubbles     the input FIFO is empty about one cycle in three
//   bp50        hit_full_n is low half the time, at random
//   bp90        hit_full_n is low 90% of the time, and the input has bubbles
//   stalls      hit_full_n drops for 20-200 cycles at a time
//   ce          ap_ce is low a third of the time, with light backpressure: no handshake while low
//
// In every mode: tok_read only while tok_empty_n, hit_write only while hit_full_n, the lane's own
// overflow check never fires, and every hit word arrives (a missing one fails the test rather than
// hanging it: the drain has a timeout).
//
//   +VEC=<dir>        the vector set: <dir>/tokens.hex and <dir>/rdump.txt
//   +MODES=<list>     a comma-free string of mode letters, default "fbpqsc":
//                     f full, b bubbles, p bp50, q bp90, s stalls, c ce

module tb;
  timeunit 1ns;
  timeprecision 1ps;

  import bitap_pkg::*;
  import bitap_tb_pkg::*;

  localparam int LATENCY = NUM_PE + 3;

  logic clk = 1'b0;
  always #5 clk = ~clk;
  logic rst = 1'b1;
  logic ce  = 1'b1;

  logic [TOK_W-1:0] tok_dout;
  logic             tok_empty_n = 1'b0;
  wire              tok_read;
  wire  [HIT_W-1:0] hit_din;
  logic             hit_full_n = 1'b0;
  wire              hit_write;

  bitap_lane dut (
    .ap_clk     (clk),
    .ap_rst     (rst),
    .ap_ce      (ce),
    .tok_dout   (tok_dout),
    .tok_empty_n(tok_empty_n),
    .tok_read   (tok_read),
    .hit_din    (hit_din),
    .hit_full_n (hit_full_n),
    .hit_write  (hit_write)
  );

  lane_vectors v;

  // ---------------------------------------------------------------- the run's state
  string       mode = "";
  int          in_k = 0;          // next token to offer
  int          out_k = 0;         // next hit word expected
  int unsigned cyc = 0;
  int unsigned read_cyc[$];       // cycle each token was read (this mode)
  int unsigned throttled = 0;     // cycles the lane held back with a token waiting (full mode)
  int unsigned lat_min = '1, lat_max = 0;
  int unsigned stall_left = 0;
  bit          active = 0;

  function automatic bit input_bubble();
    case (mode)
      "bubbles": return $urandom_range(2) == 0;
      "bp90":    return $urandom_range(3) == 0;
      default:   return 0;
    endcase
  endfunction

  function automatic bit output_full();
    case (mode)
      "bp50": return $urandom_range(1) == 0;
      "ce":   return $urandom_range(4) == 0;
      "bp90": return $urandom_range(9) != 0;
      "stalls": begin
        if (stall_left > 0) begin
          stall_left--;
          return 1;
        end
        if ($urandom_range(299) == 0) begin
          stall_left = $urandom_range(200, 20);
          return 1;
        end
        return 0;
      end
      default: return 0;
    endcase
  endfunction

  // Drive the two FIFO models for the next cycle (after the edge's handshakes are sampled).
  task automatic drive_next();
    bit avail = active && (in_k < v.n_tokens()) && !input_bubble();
    tok_empty_n <= avail;
    tok_dout    <= avail ? v.tok[in_k] : {$urandom(), $urandom(), $urandom(), $urandom(), $urandom()};
    hit_full_n  <= !(active && output_full());
    ce          <= !(active && mode == "ce" && $urandom_range(2) == 0);
  endtask

  // ---------------------------------------------------------------- handshakes, every edge
  always @(posedge clk) begin
    if (!rst) begin
      cyc++;
      if (ce !== 1'b1 && (tok_read !== 1'b0 || hit_write !== 1'b0)) tb_error("a handshake while ap_ce = 0");
      // input side
      if (tok_read === 1'b1) begin
        if (tok_empty_n !== 1'b1) tb_error("tok_read while tok_empty_n = 0");
        else begin
          read_cyc.push_back(cyc);
          in_k++;
        end
      end else if (mode == "full" && tok_empty_n === 1'b1) begin
        throttled++;
      end
      if (tok_read === 1'bx) tb_error("tok_read is X");
      // output side
      if (hit_write === 1'b1) begin
        if (hit_full_n !== 1'b1) tb_error("hit_write while hit_full_n = 0");
        else begin
          int unsigned lat;
          v.check_hit(out_k, hit_din);
          if (out_k < read_cyc.size()) begin
            lat = cyc - read_cyc[out_k];
            if (lat < lat_min) lat_min = lat;
            if (lat > lat_max) lat_max = lat;
          end else begin
            tb_error($sformatf("hit word %0d before its token was read", out_k));
          end
          out_k++;
        end
      end
      if (hit_write === 1'bx) tb_error("hit_write is X");
      drive_next();
    end
  end

  // ---------------------------------------------------------------- one mode over the whole set
  task automatic run_mode(string m);
    int unsigned timeout;
    // a fresh scoreboard for the mode: every hit word once
    v.hit_seen = new[v.n_tokens()];
    mode      = m;
    in_k      = 0;
    out_k     = 0;
    read_cyc.delete();
    throttled = 0;
    lat_min   = '1;
    lat_max   = 0;
    active    = 1;
    timeout   = 0;
    while (out_k < v.n_tokens() && timeout < 100000) begin
      @(posedge clk);
      timeout = (hit_write === 1'b1) ? 0 : timeout + 1;
    end
    active = 0;
    repeat (LATENCY + 4) @(posedge clk);
    check_true($sformatf("%s: every hit word arrived (%0d of %0d)", m, out_k, v.n_tokens()), out_k == v.n_tokens());
    check_true($sformatf("%s: no extra hit word", m), out_k == v.n_tokens() && hit_write !== 1'b1);
    v.report(0);
    if (m == "full") begin
      check_true($sformatf("full: the lane never held back a waiting token (%0d cycles)", throttled), throttled == 0);
      check_true($sformatf("full: fixed latency %0d (min %0d, max %0d)", LATENCY, lat_min, lat_max),
                 lat_min == LATENCY && lat_max == LATENCY);
    end else begin
      check_true($sformatf("%s: latency at least %0d (min %0d)", m, LATENCY, lat_min), lat_min >= LATENCY);
    end
    $display("bitap_lane %-8s: %0d tokens, %0d hit words, latency %0d..%0d cycles", m, v.n_tokens(), out_k, lat_min,
             lat_max);
  endtask

  initial begin
    string dir, modes;
    v = new();
    if (!$value$plusargs("VEC=%s", dir)) dir = "build/vectors/corner";
    if (!$value$plusargs("MODES=%s", modes)) modes = "fbpqsc";
    if (!v.load(dir)) tb_finish();
    repeat (4) @(posedge clk);
    rst <= 1'b0;
    repeat (2) @(posedge clk);
    for (int k = 0; k < modes.len(); k++) begin
      case (modes.getc(k))
        "f": run_mode("full");
        "b": run_mode("bubbles");
        "p": run_mode("bp50");
        "q": run_mode("bp90");
        "s": run_mode("stalls");
        "c": run_mode("ce");
        default: tb_error($sformatf("unknown mode letter in +MODES=%s", modes));
      endcase
    end
    tb_finish();
  end

  initial tb_watchdog(10s);

endmodule
