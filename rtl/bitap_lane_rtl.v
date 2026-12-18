// rtl/bitap_lane_rtl.v -- rtl/bitap_lane.sv with a plain Verilog-2001 port list, the top module of
// the lane's Vitis HLS RTL blackbox (hls/lane_rtl/bitap_lane_rtl.json).
//
// Two Vitis HLS 2026.1 constraints shape this file:
//   - HLS reads the blackbox top's ports itself, and its parser does not accept a SystemVerilog
//     header (a package import before the port list): so a Verilog-2001 wrapper, with literal
//     widths (TOK_W = 147, HIT_W = 12, rtl/bitap_pkg.sv);
//   - the generated RTL instantiates the blackbox under its C function's name, whatever
//     rtl_top_module_name says: so the module is named after the C function, bitap_lane_rtl.
`timescale 1ns/1ps
module bitap_lane_rtl (
    input  wire         ap_clk,
    input  wire         ap_rst,
    input  wire         ap_ce,
    input  wire [146:0] tok_dout,
    input  wire         tok_empty_n,
    output wire         tok_read,
    output wire [11:0]  hit_din,
    input  wire         hit_full_n,
    output wire         hit_write
);
    bitap_lane u_lane (
        .ap_clk     (ap_clk),
        .ap_rst     (ap_rst),
        .ap_ce      (ap_ce),
        .tok_dout   (tok_dout),
        .tok_empty_n(tok_empty_n),
        .tok_read   (tok_read),
        .hit_din    (hit_din),
        .hit_full_n (hit_full_n),
        .hit_write  (hit_write)
    );
endmodule
