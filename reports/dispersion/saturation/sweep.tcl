# Use the same clock, Liberty and SPEF as the original route screen.
source $env(MEASURE)

set corner [sta::cmd_corner]
set drivers {493 _493_/Y 492 _492_/X}
set observed [get_pins {
    _493_/Y _492_/X _494_/A _495_/A _496_/A _496_/B
    _494_/Y _495_/Y _496_/Y _497_/Y _498_/Y _501_/Y
    _510_/D _511_/D
}]

# Keep each original arc, including conditional arcs with distinct delays.
# Adding the same time to every arc into the output shifts its arrival while
# leaving its slew and both extracted branches intact. OpenSTA uses seconds
# for the graph methods and ns for the public pin properties.
foreach {number name} $drivers {
    set arcs($number) {}
    foreach edge [get_timing_edges -to [get_pins $name]] {
        foreach arc [$edge timing_arcs] {
            lappend arcs($number) [list $edge $arc \
                [$edge arc_delay $arc $corner min] [$edge arc_delay $arc $corner max]]
        }
    }
    if {![llength $arcs($number)]} {
        error "Missing timing arcs at $name"
    }
}

proc shift {number early late} {
    global arcs corner
    foreach entry $arcs($number) {
        lassign $entry edge arc lo hi
        sta::set_arc_delay $edge $arc $corner min [expr {$lo + 1e-12 * $early}]
        sta::set_arc_delay $edge $arc $corner max [expr {$hi + 1e-12 * $late}]
    }
}

proc trace_path {path} {
    global names
    set route {}
    foreach pin [$path pins] {
        if {![info exists names($pin)]} {
            set names($pin) [get_property $pin full_name]
        }
        lappend route $names($pin)
        if {[string match */Q $names($pin)]} {
            return [join [lreverse $route] " "]
        }
    }
    error "No launch Q on $route"
}

proc snapshot {mode d493 d492} {
    global observed output
    foreach pin $observed {
        set name [get_property $pin full_name]
        set vertex [$pin vertices]
        foreach sense {min max} {
            foreach edge {rise fall} {
                # Query the pin first to propagate any invalidated arrivals.
                set time [expr {1000 * [get_property $pin arrival_${sense}_$edge]}]
                set slew [expr {1000 * [get_property $pin slew_${sense}_$edge]}]
                set path [sta::vertex_worst_arrival_path_rf $vertex $edge $sense]
                set arrival [expr {1e12 * [$path arrival]}]
                if {abs($arrival - $time) > 0.01} {
                    error "Path and pin arrivals differ at $name $sense $edge"
                }
                puts $output [join [list $mode $d493 $d492 $name $sense $edge \
                    $arrival $slew [trace_path $path]] "\t"]
            }
        }
    }
}

# Recheck the receiver constraints at the ends of both sweeps. The setup
# and hold margins depend on slew and capture latency, both fixed here.
proc check_receivers {mode d493 d492} {
    global checks
    set pins [get_pins {_510_/D _511_/D}]
    foreach sense {min max} {
        foreach edge {rise fall} {
            set paths [find_timing_paths -from [all_clocks] -${edge}_to $pins \
                -path_delay $sense -group_path_count 2 -endpoint_path_count 1]
            if {[llength $paths] != 2} {
                error "Missing receiver $sense $edge check"
            }
            foreach path $paths {
                set name [get_property [get_property $path endpoint] full_name]
                set row [list $mode $d493 $d492 $name $sense $edge]
                foreach field {data_arrival_time target_clk_delay margin} {
                    lappend row [expr {1e12 * [$path $field]}]
                }
                puts $checks [join $row "\t"]
            }
        }
    }
}

set output [open arrivals.tsv w]
puts $output "mode\td493_ps\td492_ps\tpin\tsense\tedge\tarrival_ps\tslew_ps\tpath"
set checks [open checks.tsv w]
puts $checks "mode\td493_ps\td492_ps\tpin\tsense\tedge\tarrival_ps\tcapture_latency_ps\tmargin_ps"

snapshot raw 0 0
set grid [open grid.tsv r]
while {[gets $grid line] >= 0} {
    lassign $line mode d493 d492 probe
    shift 493 $d493 [expr {$mode eq "fixed" ? $d493 : 0}]
    shift 492 $d492 [expr {$mode eq "fixed" ? $d492 : 0}]
    snapshot $mode $d493 $d492
    if {$probe} {
        check_receivers $mode $d493 $d492
    }
}
close $grid
shift 493 0 0
shift 492 0 0
snapshot restored 0 0
check_receivers restored 0 0
close $checks
close $output
