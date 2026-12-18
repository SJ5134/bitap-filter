# board/bringup/run.tcl -- Vitis HLS csim or synth of the bring-up kernel (bringup_build.py runs it).
#   BU_STAGE csim|synth, BU_PROJ, BU_INC (generated include/), BU_IN_DIR / BU_OUT_DIR (csim),
#   BU_PART (default xck26-sfvc784-2LV-c), BU_PERIOD (default 10)
set script_dir [file dirname [file normalize [info script]]]
proc env_or {name default} { if {[info exists ::env($name)]} { return $::env($name) }; return $default }
set stage  [env_or BU_STAGE csim]
set proj   [env_or BU_PROJ proj]
set inc    [env_or BU_INC [file join [pwd] include]]
set in_dir [env_or BU_IN_DIR .]
set out_dir [env_or BU_OUT_DIR .]
set part   [env_or BU_PART xck26-sfvc784-2LV-c]
set period [env_or BU_PERIOD 10]
set cflags "-I$script_dir -I$inc -std=c++14"
if {$stage eq "csim"} { set proj "csim_$proj" }
open_project -reset $proj
set_top bitap_bringup
add_files [file join $script_dir bitap_bringup.cpp] -cflags $cflags
add_files -tb [file join $script_dir tb_bitap_bringup.cpp] -cflags $cflags
open_solution -reset sol
set_part $part
create_clock -period $period
if {$stage eq "csim"} {
    file mkdir $out_dir
    if {[catch {csim_design -argv "$in_dir $out_dir"} res]} { puts "BU_ERROR: csim: $res"; exit 1 }
} elseif {$stage eq "synth"} {
    if {[catch {csynth_design} res]} { puts "BU_ERROR: synth: $res"; exit 1 }
} else { puts "BU_ERROR: unknown stage $stage"; exit 1 }
close_project
puts "BU_SUCCESS: $stage"
exit 0
