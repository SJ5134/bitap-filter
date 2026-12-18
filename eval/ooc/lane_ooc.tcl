# eval/ooc/lane_ooc.tcl -- out-of-context implementation of one RTL lane (rtl/bitap_lane.sv) on the
# K26 (xck26-sfvc784-2LV-c), at one clock period: synthesis, place, route, then utilization and
# timing reports. Vivado 2026.1, batch mode:
#
#   vivado -mode batch -nojournal -source eval/ooc/lane_ooc.tcl -tclargs <period_ns> <out_dir>
#
# The clock is ap_clk. Every input and output port gets a delay of 0 against it, so port-to-register
# paths are timed against the full period too (in the kernel they come from and go to HLS FIFOs).
# The last line of <out_dir>/summary.txt is one "LANE_OOC key=value ..." line for make_table.py.

set period [lindex $argv 0]
set out    [file normalize [lindex $argv 1]]
set root   [file normalize [file join [file dirname [info script]] .. ..]]
set part   xck26-sfvc784-2LV-c
file mkdir $out

read_verilog -sv [list \
    [file join $root rtl bitap_pkg.sv] \
    [file join $root rtl bitap_pe.sv] \
    [file join $root rtl bitap_array.sv] \
    [file join $root rtl bitap_lane.sv]]

synth_design -top bitap_lane -part $part -mode out_of_context
create_clock -name ap_clk -period $period [get_ports ap_clk]
set_input_delay  -clock ap_clk 0 [get_ports -filter {DIRECTION == IN && NAME != ap_clk}]
set_output_delay -clock ap_clk 0 [all_outputs]
report_utilization -file [file join $out post_synth_util.rpt]

opt_design
place_design
phys_opt_design
route_design

report_utilization -file [file join $out post_route_util.rpt]
report_utilization -hierarchical -file [file join $out post_route_util_hier.rpt]
report_timing_summary -max_paths 10 -file [file join $out post_route_timing.rpt]
report_timing -max_paths 5 -nworst 1 -file [file join $out worst_paths.rpt]
write_checkpoint -force [file join $out lane_routed.dcp]

# --- the numbers -------------------------------------------------------------------------------
proc cell_count {pattern} {
    return [llength [get_cells -hierarchical -filter "PRIMITIVE_TYPE =~ $pattern"]]
}
set wns  [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs  [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
# Hold between the lane's own registers, and from its input ports. A port's 0 ns input delay has no
# clock-tree delay behind it, so its hold slack is a property of the out-of-context constraints, not
# of the lane; in the kernel the inputs come from HLS FIFO registers on the same clock tree.
set whs_int [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold -from [all_registers] -to [all_registers]]]
set whs_in  [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold -from [all_inputs]]]
set lut  [cell_count "CLB.LUT.*"]
set ff   [cell_count "REGISTER.SDR.*"]
set lutram [cell_count "CLB.LUTRAM.*"]
set srl  [llength [get_cells -hierarchical -filter {REF_NAME =~ SRL*}]]
set carry [cell_count "CLB.CARRY.*"]
set fmax [format "%.1f" [expr {1000.0 / ($period - $wns)}]]
set line "LANE_OOC period_ns=$period wns_ns=$wns whs_ns=$whs whs_int_ns=$whs_int whs_in_ns=$whs_in fmax_mhz=$fmax lut=$lut ff=$ff lutram=$lutram srl=$srl carry=$carry"
set f [open [file join $out summary.txt] w]
puts $f $line
close $f
puts $line
