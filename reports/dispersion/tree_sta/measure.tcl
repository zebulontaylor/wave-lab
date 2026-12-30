# Use the same propagated clock, SPEF and checks as the route screen.
source $env(MEASURE)
set fp [open fanin.tsv w]
foreach pin [get_pins -of_objects [get_cells *] -filter "direction == input"] {
    set row [list [get_property $pin full_name]]
    foreach sense {min max} {
        foreach edge {rise fall} {
            lappend row [get_property $pin arrival_${sense}_$edge]
        }
    }
    puts $fp [join $row "\t"]
}
close $fp

# Keep the earliest and latest full paths to each D in the root clock frame.
set fp [open witnesses.tsv w]
foreach pin [all_registers -data_pins] {
    foreach sense {min max} {
        set rise [get_property $pin arrival_${sense}_rise]
        set fall [get_property $pin arrival_${sense}_fall]
        set edge [expr {$sense eq "min" ? $rise <= $fall : $rise >= $fall}]
        set transition [expr {$edge ? "rise" : "fall"}]
        set paths [find_timing_paths -from [all_clocks] -${transition}_to $pin -path_delay $sense]
        foreach path $paths {
            foreach point [get_property $path points] {
                set name [get_property [get_property $point pin] full_name]
                puts $fp [join [list [get_property $pin full_name] $sense \
                    $name [get_property $point arrival]] "\t"]
            }
        }
    }
}
close $fp
