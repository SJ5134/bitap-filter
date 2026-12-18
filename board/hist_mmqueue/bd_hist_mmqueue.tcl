# board/hist_mmqueue/bd_hist_mmqueue.tcl -- the board pipe-cleaner's bitstream: the course's
# hist_mmqueue (hwdesign demos/histogram/mmqueue, unchanged) in a KV260 block design.
#
#   vivado -mode batch -nojournal -source board/hist_mmqueue/bd_hist_mmqueue.tcl -tclargs <work> [jobs]
#
# <work> is the directory board/hist_mmqueue/build.sh prepares: <work>/demo is the course demo with
# its mmqueue design synthesized for the K26 (demo/proj_mmqueue/sol/syn/verilog). Outputs:
# <work>/vivado/ (the project) and <work>/overlay/hist_mmqueue.{bit,hwh} (what PYNQ loads).
#
# The block design (plans/execution_plan.md, step 2, "Board pipe-cleaner"):
#   - Zynq UltraScale+ PS with the kv260_som board preset; pl_clk0 = 100 MHz, pl_resetn0 through a
#     proc_sys_reset;
#   - hist_mmqueue as a module reference (its RTL top, the synthesized hist_simple and Waveflow's
#     slave-adaptor RTL as project sources);
#   - M_AXI_HPM0_FPD (32-bit) -> SmartConnect -> hist_mmqueue s_axi, at 0xA000_0000 (8 KB used:
#     qcmd at +0x0000, qresp at +0x1000);
#   - m_axi_gmem0 (reads) -> SmartConnect -> S_AXI_HP0_FPD and m_axi_gmem1 (writes) -> SmartConnect
#     -> S_AXI_HP1_FPD, both seeing DDR at its physical addresses from 0: the kernel's m_axi
#     offset is off, so a word offset in a command is the physical byte address / 4.
# The HP ports are not cache coherent: the host flushes what the kernel reads and invalidates what
# it writes (board/hist_mmqueue/hist_mmqueue_host.py).

set work [file normalize [lindex $argv 0]]
set jobs [expr {[llength $argv] > 1 ? [lindex $argv 1] : 8}]
set script_dir [file dirname [file normalize [info script]]]
set part xck26-sfvc784-2LV-c
set demo [file join $work demo]
set vdir [file join $demo proj_mmqueue sol syn verilog]
set proj_dir [file join $work vivado]
set bd_name hist_bd

if {![file isdirectory $vdir]} {
    puts "HIST_BD_ERROR: no synthesized kernel in $vdir (run board/hist_mmqueue/build.sh)"
    exit 1
}

# ---- the board files: the newest kv260_som, connected to the kv260 carrier ---------------------
set som [lindex [lsort -dictionary [get_board_parts -quiet -latest_file_version "*kv260_som*"]] end]
if {$som eq ""} {
    puts "HIST_BD_ERROR: no kv260_som board part in this Vivado install"
    exit 1
}
set som_ver [lindex [split $som :] end]
set carrier "xilinx.com:kv260_carrier:som240_1_connector:$som_ver"
puts "HIST_BD: board part $som, carrier connection $carrier"

create_project -force hist_mmqueue $proj_dir -part $part
set_property board_part $som [current_project]
# The carrier's connector: not needed by this design (no carrier I/O), so a failure only warns.
if {[catch {set_property board_connections [list som240_1_connector $carrier] [current_project]} err]} {
    puts "HIST_BD: warning: no carrier connection ($err)"
}

# ---- sources: the hand-assembled top, the synthesized kernel, the adaptor RTL ------------------
# Waveflow's adaptor RTL directory, from build.sh (Vivado's own Python environment cannot run the
# venv's interpreter, so the path is found outside Vivado).
if {![info exists ::env(WAVEFLOW_RTL)] || ![file isdirectory $::env(WAVEFLOW_RTL)]} {
    puts "HIST_BD_ERROR: set WAVEFLOW_RTL to waveflow/build/rtl (build.sh does)"
    exit 1
}
set wf_rtl $::env(WAVEFLOW_RTL)
set srcs [list [file join $demo mmqueue hist_mmqueue.v]]
foreach f [glob -directory $vdir *.v] { lappend srcs $f }
foreach f {axi_slave_front.v mm_queue_in.v mm_queue_out.v mm_sync_fifo.v} { lappend srcs [file join $wf_rtl $f] }
add_files -norecurse $srcs
foreach f [glob -nocomplain -directory $vdir *.dat] { add_files -norecurse $f }
set_property top hist_mmqueue [current_fileset]
update_compile_order -fileset sources_1

# ---- the block design ---------------------------------------------------------------------------
create_bd_design $bd_name

set ps [create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e zynq_ultra_ps_e_0]
apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {apply_board_preset "1"} $ps
set_property -dict [list \
    CONFIG.PSU__USE__M_AXI_GP0 {1} \
    CONFIG.PSU__MAXIGP0__DATA_WIDTH {32} \
    CONFIG.PSU__USE__M_AXI_GP1 {0} \
    CONFIG.PSU__USE__M_AXI_GP2 {0} \
    CONFIG.PSU__USE__S_AXI_GP2 {1} \
    CONFIG.PSU__USE__S_AXI_GP3 {1} \
    CONFIG.PSU__FPGA_PL0_ENABLE {1} \
    CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ {100} \
] $ps

set rst [create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset proc_sys_reset_0]
set hist [create_bd_cell -type module -reference hist_mmqueue hist_mmqueue_0]
set sc_ctl [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect sc_ctl]
set sc_rd  [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect sc_rd]
set sc_wr  [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect sc_wr]
foreach sc [list $sc_ctl $sc_rd $sc_wr] {
    set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {1}] $sc
}

# clock and reset: everything on pl_clk0
set clk [get_bd_pins zynq_ultra_ps_e_0/pl_clk0]
connect_bd_net $clk \
    [get_bd_pins zynq_ultra_ps_e_0/maxihpm0_fpd_aclk] \
    [get_bd_pins zynq_ultra_ps_e_0/saxihp0_fpd_aclk] \
    [get_bd_pins zynq_ultra_ps_e_0/saxihp1_fpd_aclk] \
    [get_bd_pins proc_sys_reset_0/slowest_sync_clk] \
    [get_bd_pins hist_mmqueue_0/ap_clk] \
    [get_bd_pins sc_ctl/aclk] [get_bd_pins sc_rd/aclk] [get_bd_pins sc_wr/aclk]
connect_bd_net [get_bd_pins zynq_ultra_ps_e_0/pl_resetn0] [get_bd_pins proc_sys_reset_0/ext_reset_in]
connect_bd_net [get_bd_pins proc_sys_reset_0/peripheral_aresetn] \
    [get_bd_pins hist_mmqueue_0/ap_rst_n] \
    [get_bd_pins sc_ctl/aresetn] [get_bd_pins sc_rd/aresetn] [get_bd_pins sc_wr/aresetn]

# the module reference: tie its clock to all three AXI interfaces (its reset, ap_rst_n, is inferred)
set_property CONFIG.ASSOCIATED_BUSIF {s_axi:m_axi_gmem0:m_axi_gmem1} [get_bd_pins hist_mmqueue_0/ap_clk]

# AXI
connect_bd_intf_net [get_bd_intf_pins zynq_ultra_ps_e_0/M_AXI_HPM0_FPD] [get_bd_intf_pins sc_ctl/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins sc_ctl/M00_AXI] [get_bd_intf_pins hist_mmqueue_0/s_axi]
connect_bd_intf_net [get_bd_intf_pins hist_mmqueue_0/m_axi_gmem0] [get_bd_intf_pins sc_rd/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins sc_rd/M00_AXI] [get_bd_intf_pins zynq_ultra_ps_e_0/S_AXI_HP0_FPD]
connect_bd_intf_net [get_bd_intf_pins hist_mmqueue_0/m_axi_gmem1] [get_bd_intf_pins sc_wr/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins sc_wr/M00_AXI] [get_bd_intf_pins zynq_ultra_ps_e_0/S_AXI_HP1_FPD]

# addresses: the queues at 0xA000_0000 for the PS; all of DDR for each kernel master
assign_bd_address
set seg [get_bd_addr_segs -of_objects [get_bd_addr_spaces zynq_ultra_ps_e_0/Data] -filter {NAME =~ *hist_mmqueue_0*}]
if {$seg ne ""} {
    # range first: assign_bd_address gives the 32-bit slave its whole 4 GB, which fits no aperture
    set_property range 64K $seg
    set_property offset 0xA0000000 $seg
}
foreach s [get_bd_addr_segs] { puts "HIST_BD: segment $s offset [get_property offset $s] range [get_property range $s]" }

validate_bd_design
save_bd_design

# ---- wrapper, bitstream -------------------------------------------------------------------------
set bd_file [get_files ${bd_name}.bd]
generate_target all $bd_file
make_wrapper -files $bd_file -top
set wrapper [glob [file join $proj_dir hist_mmqueue.gen sources_1 bd $bd_name hdl ${bd_name}_wrapper.v]]
add_files -norecurse $wrapper
set_property top ${bd_name}_wrapper [current_fileset]
update_compile_order -fileset sources_1

launch_runs impl_1 -to_step write_bitstream -jobs $jobs
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    puts "HIST_BD_ERROR: implementation did not finish: [get_property STATUS [get_runs impl_1]]"
    exit 1
}

open_run impl_1
report_utilization -file [file join $work utilization.rpt]
report_timing_summary -file [file join $work timing_summary.rpt]
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]

set ov [file join $work overlay]
file mkdir $ov
set bit [lindex [glob [file join $proj_dir hist_mmqueue.runs impl_1 *.bit]] 0]
file copy -force $bit [file join $ov hist_mmqueue.bit]
set hwh [lindex [glob [file join $proj_dir hist_mmqueue.gen sources_1 bd $bd_name hw_handoff ${bd_name}.hwh]] 0]
file copy -force $hwh [file join $ov hist_mmqueue.hwh]
puts "HIST_BD_DONE: overlay in $ov (WNS $wns ns)"
exit 0
