# hls/run.tcl -- Vitis HLS for the Bitap kernel (hls/bitap_build.py runs it; it sets the variables).
#
#   BK_STAGE   csim | synth       the kernel bitap_kernel
#              lane_synth          the HLS lane alone (bitap_lane_hls), synthesized and, with
#                                  BK_IMPL=1, implemented out of context (step 5's comparison)
#   BK_LANE    hls | rtl           rtl: -DLANE_RTL and lane l as the RTL blackbox bitap_lane_rtl<l>,
#                                  one per lane (copies of hls/lane_rtl/bitap_lane_rtl.json that
#                                  bitap_build.py writes to BK_BB); C simulation then runs its C body
#   BK_L       lanes, 1..4 (default 4)
#   BK_PROJ    project directory (created in the current directory; csim gets csim_<proj>)
#   BK_INC     the generated include/ directory
#   BK_BB      the generated per-lane blackboxes (default: lane_rtl/ next to BK_INC)
#   BK_IN_DIR / BK_OUT_DIR   csim: mem_in.bin + cmds.bin in, mem_out.bin + resp.bin out
#   BK_PART    default xck26-sfvc784-2LV-c (KV260)      BK_PERIOD  default 10 (ns)
#
# By hand, from a work directory, after `python hls/bitap_build.py --through headers`:
#   BK_STAGE=synth BK_LANE=hls BK_L=1 BK_INC=<repo>/build/hls/include vitis-run --mode hls --tcl <repo>/hls/run.tcl
set script_dir [file dirname [file normalize [info script]]]
proc env_or {name default} { if {[info exists ::env($name)]} { return $::env($name) }; return $default }
set stage   [env_or BK_STAGE csim]
set lane    [env_or BK_LANE hls]
set nl      [env_or BK_L 4]
set proj    [env_or BK_PROJ proj]
set inc     [env_or BK_INC [file join [pwd] include]]
set bb      [env_or BK_BB [file join [file dirname $inc] lane_rtl]]
set in_dir  [env_or BK_IN_DIR .]
set out_dir [env_or BK_OUT_DIR .]
set part    [env_or BK_PART xck26-sfvc784-2LV-c]
set period  [env_or BK_PERIOD 10]
set impl    [env_or BK_IMPL 0]
set kdir    [file join $script_dir kernel]

set cflags "-I$kdir -I$inc -std=c++14 -DBITAP_L=$nl"
if {$lane eq "rtl"} { append cflags " -DLANE_RTL" }
if {$stage eq "csim"} { set proj "csim_$proj" }

open_project -reset $proj
if {$stage eq "lane_synth"} {
    set_top bitap_lane_hls
    add_files [file join $kdir bitap_lane_hls.cpp] -cflags $cflags
} else {
    set_top bitap_kernel
    add_files [file join $kdir bitap_kernel.cpp] -cflags $cflags
    if {$lane eq "rtl"} {
        # One blackbox per lane: Vitis clones a function that several tasks run, and C synthesis
        # crashes on a cloned blackbox (hls/lane_rtl/README.md, rule 6)
        for {set l 0} {$l < $nl} {incr l} {
            add_files -blackbox [file normalize [file join $bb bitap_lane_rtl$l.json]]
        }
    } else {
        add_files [file join $kdir bitap_lane_hls.cpp] -cflags $cflags
    }
    add_files -tb [file join $kdir tb_bitap_kernel.cpp] -cflags $cflags
}
open_solution -reset -flow_target vivado sol
set_part $part
create_clock -period $period

switch -- $stage {
    csim {
        file mkdir $out_dir
        if {[catch {csim_design -argv "$in_dir $out_dir"} res]} { puts "BK_ERROR: csim: $res"; exit 1 }
    }
    synth {
        if {[catch {csynth_design} res]} { puts "BK_ERROR: synth: $res"; exit 1 }
    }
    lane_synth {
        if {[catch {csynth_design} res]} { puts "BK_ERROR: synth: $res"; exit 1 }
        if {$impl} {
            if {[catch {export_design -flow impl -format ip_catalog} res]} { puts "BK_ERROR: impl: $res"; exit 1 }
        }
    }
    default { puts "BK_ERROR: unknown stage $stage"; exit 1 }
}
close_project
puts "BK_SUCCESS: $stage (lane $lane, L $nl)"
exit 0
