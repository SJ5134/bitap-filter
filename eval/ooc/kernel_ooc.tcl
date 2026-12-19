# eval/ooc/kernel_ooc.tcl -- out-of-context implementation of a synthesized Bitap kernel on the K26
# (xck26-sfvc784-2LV-c), at one clock period: synthesis, place, route, then utilization (whole
# kernel and per task) and timing reports. The kernel's RTL is what Vitis HLS wrote to
# build/hls/<variant>/proj/sol/syn/verilog: its .v files, and for the RTL lane the .sv files of the
# blackbox, which Vitis copies there. Vivado 2026.1, batch mode:
#
#   vivado -mode batch -nojournal -source eval/ooc/kernel_ooc.tcl -tclargs <verilog dir> <top> <period_ns> <out_dir>
#
# eval/ooc/run_kernel_ooc.sh runs it for each variant. As in lane_ooc.tcl, the clock is ap_clk and
# every other port gets a 0 ns input or output delay against it, so port-to-register paths are timed
# against the full period. The last line of <out_dir>/summary.txt is one "KERNEL_OOC key=value ..."
# line for make_kernel_table.py.

set vdir   [file normalize [lindex $argv 0]]
set top    [lindex $argv 1]
set period [lindex $argv 2]
set out    [file normalize [lindex $argv 3]]
set part   xck26-sfvc784-2LV-c
file mkdir $out

set v  [lsort [glob -nocomplain -directory $vdir *.v]]
set sv [lsort [glob -nocomplain -directory $vdir *.sv]]
# the package before the files that import it
set pkg [lsearch -all -inline $sv *bitap_pkg.sv]
set sv  [concat $pkg [lsearch -all -inline -not $sv *bitap_pkg.sv]]
if {[llength $v] == 0} { puts "KERNEL_OOC_ERROR: no .v files in $vdir"; exit 1 }
read_verilog $v
if {[llength $sv]} { read_verilog -sv $sv }

synth_design -top $top -part $part -mode out_of_context
create_clock -name ap_clk -period $period [get_ports ap_clk]
set_input_delay  -clock ap_clk 0 [get_ports -filter {DIRECTION == IN && NAME != ap_clk}]
set_output_delay -clock ap_clk 0 [all_outputs]
report_utilization -file [file join $out post_synth_util.rpt]

opt_design
place_design
phys_opt_design
route_design

report_utilization -file [file join $out post_route_util.rpt]
report_utilization -hierarchical -hierarchical_depth 1 -file [file join $out post_route_util_hier.rpt]
report_timing_summary -max_paths 10 -file [file join $out post_route_timing.rpt]
report_timing -max_paths 5 -nworst 1 -file [file join $out worst_paths.rpt]

# --- the numbers -------------------------------------------------------------------------------
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
set whs_int [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold -from [all_registers] -to [all_registers]]]
set fmax [format "%.1f" [expr {1000.0 / ($period - $wns)}]]
set line "KERNEL_OOC top=$top period_ns=$period wns_ns=$wns whs_ns=$whs whs_int_ns=$whs_int fmax_mhz=$fmax"
set f [open [file join $out summary.txt] w]
puts $f $line
close $f
puts $line
