# hls/bb_stub/run.tcl -- Vitis HLS script for the blackbox test design bb_top: csim or synth.
#
# From environment variables (bb_build.py sets them; it also runs Vitis in the work directory):
#   BB_STAGE    csim | synth
#   BB_LANE     0 = the stub (bitap_lane_stub.json), 1 = the real lane (../lane_rtl/bitap_lane_rtl.json)
#   BB_WRAP     0 = the blackbox is the hls::task body, 1 = a task body calls it
#   BB_PROJ     the project directory (created in the current directory)
#   BB_IN_DIR   csim: where the testbench reads s_in.bin and n_hits.txt
#   BB_OUT_DIR  csim: where it writes s_out.bin
#   BB_PART     default xck26-sfvc784-2LV-c (the KV260's K26)
#   BB_PERIOD   default 10 (ns)
#
# By hand, from a work directory:
#   BB_STAGE=synth BB_LANE=0 BB_WRAP=0 BB_PROJ=proj vitis-run --mode hls --tcl <repo>/hls/bb_stub/run.tcl

set script_dir [file dirname [file normalize [info script]]]
proc env_or {name default} {
    if {[info exists ::env($name)]} { return $::env($name) }
    return $default
}
set stage  [env_or BB_STAGE  "csim"]
set lane   [env_or BB_LANE   "0"]
set wrap   [env_or BB_WRAP   "0"]
set proj   [env_or BB_PROJ   "proj"]
set in_dir [env_or BB_IN_DIR "."]
set out_dir [env_or BB_OUT_DIR "."]
set part   [env_or BB_PART   "xck26-sfvc784-2LV-c"]
set period [env_or BB_PERIOD "10"]

if {$lane == 0} {
    set bb_json [file join $script_dir bitap_lane_stub.json]
} else {
    set bb_json [file normalize [file join $script_dir .. lane_rtl bitap_lane_rtl.json]]
}
set cflags "-I$script_dir -std=c++14 -DBB_LANE=$lane -DBB_WRAP=$wrap"
if {$stage eq "csim"} { set proj "csim_$proj" }

open_project -reset $proj
set_top bb_top
add_files [file join $script_dir bb_top.cpp] -cflags $cflags
add_files -blackbox $bb_json
add_files -tb [file join $script_dir tb_bb_top.cpp] -cflags $cflags
open_solution -reset -flow_target vivado sol
set_part $part
create_clock -period $period

switch -- $stage {
    csim {
        file mkdir $out_dir
        if {[catch {csim_design -argv "$in_dir $out_dir"} res]} {
            puts "BB_ERROR: C simulation failed: $res"
            exit 1
        }
    }
    synth {
        if {[catch {csynth_design} res]} {
            puts "BB_ERROR: C synthesis failed: $res"
            exit 1
        }
    }
    default {
        puts "BB_ERROR: unknown stage $stage"
        exit 1
    }
}
close_project
puts "BB_SUCCESS: $stage (lane $lane, wrap $wrap)"
exit 0
