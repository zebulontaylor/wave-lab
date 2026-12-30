# Measure register and gate-enable deadlines on the same propagated clock.
read_liberty $env(LIB)
read_verilog burst.v
link_design wave_clock_bridge
set_cmd_units -time ns -capacitance pF
create_clock -period $env(PERIOD) -waveform [list 0 $env(HIGH)] [get_ports tile_clk]
read_spef burst.spef
report_parasitic_annotation -report_unannotated
set_propagated_clock [all_clocks]
set_input_transition 0.1 [all_inputs]
set_input_transition 0.018 [get_ports tile_clk]
set_load 0.003 [all_outputs]
set_load 0.039 [get_ports burst]
set_input_delay -clock tile_clk 0 [get_ports rst]
set_timing_derate -early 0.95
set_timing_derate -late 1.05
set_clock_uncertainty 0.020 [all_clocks]
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_pulse_width_checks -digits 6 > widths.rpt
foreach {name ends} [list bridge [all_registers -data_pins] gate [get_pins gate/GATE]] {
    report_checks -from [all_registers] -to $ends -path_delay min_max \
        -endpoint_path_count 8 -group_path_count 64 -format json > $name.json
}
