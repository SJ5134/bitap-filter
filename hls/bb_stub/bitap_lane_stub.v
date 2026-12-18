// hls/bb_stub/bitap_lane_stub.v -- a pass-through stand-in for rtl/bitap_lane.sv, with the same
// ports, to prove the Vitis HLS RTL-blackbox flow (csim, synthesis, XSI) before the real lane
// exists (plans/execution_plan.md, step 2, "Blackbox stub").
//
// One hit word per token, one register stage: hit = {last, d = dmax, found = first, i}, which the
// C model (bitap_lane_stub.cpp) computes the same way. Plain Verilog-2001 on purpose: the stub tests
// the blackbox mechanics, not the SystemVerilog support.
`timescale 1ns/1ps
module bitap_lane_stub (
    input  wire         ap_clk,
    input  wire         ap_rst,         // synchronous, active high
    input  wire         ap_ce,          // clock enable: no handshake while low
    input  wire [146:0] tok_dout,
    input  wire         tok_empty_n,
    output wire         tok_read,
    output wire [11:0]  hit_din,
    input  wire         hit_full_n,
    output wire         hit_write
);
    reg        out_v;
    reg [11:0] out_d;
    wire can_load = !out_v || hit_full_n;   // the slot is free, or empties this cycle

    assign tok_read  = ap_ce && tok_empty_n && can_load;
    assign hit_write = ap_ce && out_v && hit_full_n;
    assign hit_din   = out_d;

    always @(posedge ap_clk) begin
        if (ap_rst) begin
            out_v <= 1'b0;
        end else if (tok_read) begin
            out_v <= 1'b1;
        end else if (hit_write) begin
            out_v <= 1'b0;
        end
        if (tok_read)
            // {last, d = dmax, found = first, i}
            out_d <= {tok_dout[136], tok_dout[146:144], tok_dout[135], tok_dout[134:128]};
    end
endmodule
