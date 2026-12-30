#!/usr/bin/env bash
# Send only the test's inputs. A failed master must never reopen on another CAE backend.
set -euo pipefail
lab=$(cd "$(dirname "$0")/.." && pwd)
project=${1-}
case "$project" in
    wave-rv32|wave-array|wave-physical) repo=$project ;;
    # vcs.py validates exact RV32 targets before generating or staging files.
    wave-rv32-*) repo=wave-rv32 ;;
    wave-defer) repo=wave-eda ;;
    wave-csa-explore) repo=wave-array ;;
    wave-fec-gate|wave-int8-gate) repo=wave-physical ;;
    wave-fec*|wave-generic|wave-int8|wave-int8-mapped|wave-ws4|wave-m2-fast) repo=wave-array ;;
    wave-int8-sliced|wave-int8-sliced-mapped|wave-int8-fast|wave-int8-fast-mapped) repo=wave-array ;;
    wave-small|wave-array-elastic|wave-tiled|wave-clock|wave-strobe-control|wave-surfing|wave-surfing-optimized|wave-surfing-single-rail|wave-surfing-single-rail-dot) repo=wave-array ;;
    wave-fixtures|wave-gate|wave-elastic|wave-closedloop|wave-pvt|wave-pareto|wave-strobe) repo=wave-physical ;;
    wave-autoclock|wave-oscillator) repo=wave-lab ;;
    *)
        echo "Usage: $0 PROJECT [OPTION]" >&2
        echo "See scripts/vcs.py --help for projects and README.md for CAE setup." >&2
        echo "RV32 options: wave-rv32-selected DIR, wave-rv32-ff [idle], wave-rv32-calibrated [idle], wave-rv32-dot-pulses [trace]" >&2
        exit 2 ;;
esac
if [[ $project == wave-gate || $project == wave-elastic || $project == wave-closedloop ||
      $project == wave-pvt || $project == wave-pareto || $project == wave-fec-gate || $project == wave-strobe ||
      $project == wave-int8-gate || $repo == wave-lab ]]; then
    [[ $# == 2 && $2 =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*$ ]] || {
        echo "Expected $project TRIAL, with a single directory name" >&2
        exit 2
    }
elif [[ $project == wave-surfing-single-rail || $project == wave-surfing-single-rail-dot ]]; then
    [[ $# == 2 && -d $2 ]] || { echo "Expected a mapped single-rail directory" >&2; exit 2; }
    variant=$(cd -- "$2" && pwd -P)
    set -- "$project"
elif [[ $project == wave-ws4 ]]; then
    [[ $# == 2 && $2 =~ ^(pipe|group)[124]$ ]] || {
        echo "Expected wave-ws4 with pipe1, pipe2, pipe4, group1, group2 or group4" >&2
        exit 2
    }
elif [[ $project == wave-generic ]]; then
    candidates=("${@:2}")
elif [[ $project == wave-surfing-optimized ]]; then
    [[ $# == 2 && $2 =~ ^(staggered|fanout|fused)$ ]] || {
        echo "Expected $project with staggered, fanout or fused" >&2
        exit 2
    }
elif [[ $project == wave-fec-trained ]]; then
    [[ $# == 2 ]] || exit 2
elif [[ $project == wave-fec || $project == wave-fec-pulses ]]; then
    [[ $# == 1 || $# == 2 ]] || exit 2
    fec_mode=${2-smoke}
elif [[ $project == wave-rv32-selected ]]; then
    [[ $# == 2 && -d $2 ]] || { echo "Expected a local execution directory" >&2; exit 2; }
    # Only send the selected graph's generated HDL, never the local path.
    execution=$(cd -- "$2" && pwd -P)
    set -- "$project"
elif [[ $project == wave-rv32-calibrated || $project == wave-rv32-ff ]]; then
    [[ $# == 1 || ( $# == 2 && $2 == idle ) ]] || exit 2
elif [[ $project == wave-rv32-dot-pulses ]]; then
    [[ $# == 1 || ( $# == 2 && $2 == trace ) ]] || exit 2
else
    [[ $# == 1 ]] || exit 2
fi
design=$(cd "$lab/../$repo" && pwd -P)
# Resolve a trial's source list when it reaches the front of the queue.
# Concurrent SSH logins to the CAE pool can fail before authentication.
mkdir -p "$lab/build" "$design/build/vcs"
exec 9>"$lab/build/cae.lock"
flock 9
logs=
if [[ $project == wave-generic ]]; then
    # Stage each selection in its own run. A later search can replace the
    # candidate while this regression still has its original proof inputs.
    logs=$(mktemp -d "$design/build/vcs/run.XXXXXXXX")
    echo "Local results in $logs"
    python3 -B "$design/surfing/generic/prepare.py" "$logs" "${candidates[@]}"
    set -- "$project" "${logs##*/}"
fi
files=$(python3 "$lab/scripts/vcs.py" "$@" --sources)
printf -v arguments ' %q' "$@"
mapfile -t sources <<< "$files"
checks=()
trial=
rv32_generator=()
check_rv32_outputs() {
    local output
    for output in "$@"; do
        if [[ $output == build/rv32_surf/* && $(realpath -m "$design/$output") != "$design/$output" ]]; then
            echo "Linked RV32 output ${output##*/}" >&2
            exit 2
        fi
    done
}
# Check the ROM as well as generated HDL before running a local emitter.
if [[ $project == wave-rv32-* ]]; then check_rv32_outputs "${sources[@]}"; fi
case "$project" in
    wave-rv32-pc-board-pulses)
        checker=surfing/pc_board/bench/run.py
        checks=(tb/rv32_surf.py tb/rv32_surf_programs.py tb/rv32_tb.sv tb/rv32_surf_checksum.c "$checker"
                surfing/pc_board/{compile.py,model.sv} build/rv32_surf/pc_board/pc_board.json)
        check_rv32_outputs "${checks[@]}"
        (cd "$design" && python3 -B "$checker" --project "$project" --generate) ;;
    wave-rv32-pc-only*)
        checker=surfing/pc_only/bench/run.py
        checks=(tb/rv32_surf.py tb/rv32_surf_programs.py tb/rv32_tb.sv "$checker"
                surfing/pc_only/{compile.py,stress/phases.py,model.sv})
        if [[ $project == wave-rv32-pc-only-tt* ]]; then
            checks+=(surfing/pc_only/trial.py build/rv32_surf/pc_tt/pc_only.json)
        else
            checks+=(build/rv32_surf/pc/pc_only.json)
        fi
        check_rv32_outputs "${checks[@]}"
        (cd "$design" && python3 -B "$checker" --project "$project" --generate) ;;
    wave-rv32-dual*|wave-rv32-scoreboard*|wave-rv32-busy*)
        checker=surfing/dual/bench/run.py
        checks=(tb/rv32_surf.py tb/rv32_surf_programs.py tb/rv32_tb.sv tb/rv32_surf_checksum.c "$checker")
        if [[ $project == *-pulses && $project != wave-rv32-dual-pulses ]]; then
            checks+=(surfing/control_burst/early.py)
        fi
        if [[ $project == *-pulses ]]; then
            checks+=(surfing/control_burst/generate.py surfing/exec/{graph.json,pulses.py,profiles/calibrated.json})
        fi
        check_rv32_outputs "${checks[@]}"
        (cd "$design" && python3 -B "$checker" --project "$project" --generate) ;;
    wave-rv32-*)
        checks=(tb/rv32_surf.py tb/rv32_surf_programs.py tb/rv32_tb.sv tb/rv32_surf_checksum.c)
        checker=tb/rv32_surf.py
        image=programs.hex
        if [[ $project == wave-rv32-control* || $project == wave-rv32-ops* || $project == wave-rv32-burst* ||
              $project == wave-rv32-fast* || $project == wave-rv32-state* ]]; then
            checker=tb/rv32_surf_control.py
            checks+=("$checker" tb/rv32_surf_models.py)
            rv32_generator=(python3 -B tb/rv32_surf_models.py "$project")
            if [[ $project == wave-rv32-burst* ]]; then
                checks+=(surfing/control_burst/generate.py)
            elif [[ $project == wave-rv32-state* ]]; then
                checks+=(surfing/state_cut/compile.py)
            elif [[ $project == wave-rv32-ops* || $project == wave-rv32-fast* ]]; then
                checks+=(surfing/ops/logic.sv surfing/cones/{emit.py,model.py}
                         build/rv32_surf/cones/rv32_surf_logic_{graph,manifest,model,profile}.json)
            fi
            if [[ $project == wave-rv32-ops-pulses || $project == wave-rv32-fast-pulses || $project == wave-rv32-control-pulses ]]; then
                checks+=(surfing/exec/{graph.json,generate.py,pulses.py,profiles/target_clock.json}
                         build/rv32_surf/target_clock_profile.json)
            fi
            image=control.hex
        fi
        if [[ $project == wave-rv32-retimed ]]; then image=extended.hex; fi
        if [[ $project == wave-rv32-dot* ]]; then
            image=dot.hex
            checks+=(tb/rv32_surf_dot8.c tb/rv32_surf_dot8.h rtl/rv32_surf_retimed.sv
                     surfing/dot8/{core.py,emit.py,dot4.json,timing.json})
            (cd "$design" && python3 -B surfing/dot8/core.py && python3 -B surfing/dot8/emit.py --check)
        fi
        python3 -B "$design/$checker" --project "$project" --generate "$design/build/rv32_surf/$image"
        if [[ $project == wave-rv32-selected ]]; then
            checks+=(surfing/exec/{generate.py,selection.py,operation.json,operation.sv}
                     build/rv32_surf/selected/{graph,mapping,selection}.json)
            rv32_generator=(python3 -B surfing/exec/generate.py --execution "$execution")
        elif [[ $project == wave-rv32-slow || $project == wave-rv32-ff || $project == wave-rv32-calibrated ]]; then
            rv32_variant=${project#wave-rv32-}
            checks+=(surfing/exec/graph.json surfing/exec/generate.py surfing/exec/pulses.py
                     "surfing/exec/profiles/$rv32_variant.json"
                     "build/rv32_surf/${rv32_variant}_profile.json")
            rv32_generator=(python3 -B surfing/exec/pulses.py --variant "$rv32_variant")
        fi
        if ((${#rv32_generator[@]})); then
            check_rv32_outputs "${checks[@]}"
            (cd "$design" && "${rv32_generator[@]}")
        fi ;;
    wave-oscillator)
        trial="build/oscillator/$2"
        checks=("$trial/manifest.json" "$trial/timing.json") ;;
    wave-autoclock)
        trial="build/autoclock/$2"
        checks=("$trial/manifest.json") ;;
    wave-int8-gate|wave-strobe)
        trial="build/gate/$2" ;;
    wave-gate|wave-elastic|wave-closedloop|wave-pvt|wave-pareto|wave-fec-gate)
        trial="build/gate/$2"
        checks=("$trial/manifest.json" "$trial/timing.json")
        if [[ $project == wave-closedloop || $project == wave-pvt ]]; then
            checks+=("$trial/sensor_manifest.json" "$trial/sensor_timing.json" "$trial/table.json")
            if [[ $project == wave-closedloop ]]; then checks+=("$trial/directional.json"); fi
        elif [[ $project == wave-gate && -f "$design/$trial/table.json" && -f "$design/$trial/directional.json" ]]; then
            checks+=("$trial/table.json" "$trial/directional.json")
        fi ;;
    wave-fec-trained|wave-fec-shift)
        case_name=${project#wave-fec-}
        checker=surfing/fec/pulses/$case_name.py
        checks=("$checker" "build/fec/$case_name/$case_name.json")
        fec_options=(--out "build/fec/$case_name")
        if [[ $project == wave-fec-trained ]]; then fec_options+=(--case "$2"); fi
        for output in "${sources[@]}" "${checks[@]}"; do
            [[ $(realpath -m "$design/$output") == "$design/$output" ]] || {
                echo "Linked FEC input $output" >&2
                exit 2
            }
        done
        (cd "$design" && python3 -B "$checker" "${fec_options[@]}") ;;
    wave-fec*)
        checks=(surfing/fec/reference/rs544.py)
        fec_options=()
        case "$project" in
            wave-fec)
                checker=surfing/fec/bench/run.py
                checks+=(surfing/fec/syndrome/generate.py build/fec/bench/{plan.json,kernels.hex})
                fec_options=(--project "$project" --mode "$fec_mode") ;;
            wave-fec-pulses)
                checker=surfing/fec/bench/pulse.py
                checks+=(surfing/fec/{bench/run.py,syndrome/generate.py,pulses/emit.py,pulses/adapter.py}
                         build/fec/bench/plan.json build/fec/pulses/hashes.json)
                fec_options=(--mode "$fec_mode") ;;
            wave-fec-bank)
                checker=surfing/fec/bench/bank.py
                checks+=(surfing/fec/{bench/run.py,syndrome/generate.py,reference/vectors.py}) ;;
            wave-fec-tx*)
                checker=surfing/fec/encoder/run.py
                checks+=(surfing/fec/{encoder/generate.py,reference/annex.py,syndrome/generate.py})
                if [[ $project == wave-fec-tx-pulses ]]; then
                    checks+=(surfing/fec/pulses/{adapter.py,register.py} build/fec/encoder/pulses.json)
                    fec_options=(--pulses)
                elif [[ $project == wave-fec-tx-group4 ]]; then
                    checks+=("$checker" surfing/fec/encoder/group4/generate.py)
                    checker=surfing/fec/encoder/group4/run.py
                fi ;;
            wave-fec-key4)
                checker=surfing/fec/key/interleaved/run.py
                checks+=(surfing/fec/key/run.py) ;;
            wave-fec-key)
                checker=surfing/fec/key/run.py ;;
            wave-fec-eval)
                checker=surfing/fec/eval/run.py
                checks+=(surfing/fec/{eval,syndrome}/generate.py) ;;
            wave-fec-roundtrip*|wave-fec-link-projected)
                checker=surfing/fec/rx/roundtrip.py
                checks+=(surfing/fec/{encoder,eval,syndrome}/generate.py surfing/fec/pulses/{adapter,register}.py
                         surfing/fec/decoder/__init__.py)
                if [[ $project == *-projected ]]; then
                    checks+=(surfing/fec/pulses/{projected,projected_tx}.py build/fec/pulses/{projected,projected_tx}.json)
                    if [[ $project == wave-fec-link-projected ]]; then
                        checks+=("$checker" surfing/fec/gearbox/{vectors.py,fec_link.sv})
                        checker=surfing/fec/gearbox/projected.py
                    else
                        fec_options=(--projected)
                    fi
                else
                    checks+=(build/fec/pulses/register.json build/fec/encoder/pulses.json)
                fi ;;
            wave-fec-sparse*)
                checker=surfing/fec/sparse/run.py
                checks+=(surfing/fec/{eval/generate.py,eval/run.py,syndrome/generate.py,rx/fec_rx.sv,rx/run.py})
                if [[ $project == wave-fec-sparse-pulses ]]; then
                    checks+=(surfing/fec/{eval/products/active.py,eval/products/generate.py,pulses/product.py,pulses/trained.py})
                    fec_options=(--pulses)
                fi ;;
            wave-fec-pair*)
                checker=surfing/fec/eval/products/pair/run.py
                checks+=(surfing/fec/{eval/products,eval,syndrome}/generate.py surfing/fec/eval/products/{run,active,pair/render}.py
                         surfing/fec/pulses/{product,trained}.py surfing/fec/rx/fec_rx.sv build/fec/pair/profile.json)
                if [[ $project == wave-fec-pair-trained ]]; then fec_options=(--trained); fi ;;
            wave-fec-products|wave-fec-products-rx*)
                checker=surfing/fec/eval/products/run.py
                checks+=(surfing/fec/{eval/products,eval,syndrome}/generate.py)
                if [[ $project == wave-fec-products-rx* ]]; then
                    checks+=("$checker" surfing/fec/pulses/{product,trained}.py build/fec/products_path/profile.json)
                    checker=surfing/fec/eval/products/active.py
                    if [[ $project == wave-fec-products-rx-trained ]]; then fec_options=(--trained); fi
                fi ;;
            wave-fec-lane)
                checker=surfing/fec/rx/lane.py
                checks+=(surfing/fec/rx/{fec_rx.sv,key4.py,run.py} surfing/fec/{encoder/group4,fold,syndrome,eval}/generate.py
                         surfing/fec/{syndrome/balanced.py,decoder/__init__.py}) ;;
            wave-fec-rx*)
                checker=surfing/fec/rx/run.py
                checks+=(surfing/fec/{eval,syndrome}/generate.py)
                if [[ $project == wave-fec-rx-key4 ]]; then
                    checks+=("$checker" surfing/fec/rx/fec_rx.sv)
                    checker=surfing/fec/rx/key4.py
                elif [[ $project == wave-fec-rx-pulses ]]; then
                    checks+=(surfing/fec/pulses/{adapter.py,register.py} build/fec/pulses/register.json)
                    fec_options=(--pulses)
                elif [[ $project == wave-fec-rx-projected ]]; then
                    checks+=("$checker" surfing/fec/rx/fec_rx_tb.sv surfing/fec/pulses/{adapter.py,register.py,projected.py}
                             build/fec/pulses/projected.json)
                    checker=surfing/fec/rx/projected.py
                fi ;;
            wave-fec-link|wave-fec-striped|wave-fec-channel)
                checker=surfing/fec/gearbox/vectors.py
                checks+=(surfing/fec/{eval,syndrome,encoder}/generate.py)
                if [[ $project == wave-fec-striped ]]; then
                    checks+=("$checker")
                    checker=surfing/fec/gearbox/striped.py
                elif [[ $project == wave-fec-channel ]]; then
                    checks+=("$checker" surfing/fec/channel/{cases,lanes}.py surfing/fec/decoder/__init__.py)
                    checker=surfing/fec/channel/run.py
                fi ;;
            wave-fec-fold)
                checker=surfing/fec/fold/run.py
                checks+=(surfing/fec/{fold,syndrome}/generate.py) ;;
        esac
        checks+=("$checker")
        for output in "${sources[@]}" "${checks[@]}"; do
            [[ $(realpath -m "$design/$output") == "$design/$output" ]] || {
                echo "Linked FEC input $output" >&2
                exit 2
            }
        done
        (cd "$design" && python3 -B "$checker" "${fec_options[@]}" --generate) ;;
    wave-defer)
        generated=build/defer/dot_bias
        checks=(surfing/defer/{__init__.py,emit.py,example.py,dot_bias.sv,dot_bias.json}
                "$generated"/{graph.json,plan.json})
        for output in "${sources[@]}" "${checks[@]}"; do
            [[ $(realpath -m "$design/$output") == "$design/$output" ]] || {
                echo "Linked defer input $output" >&2
                exit 2
            }
        done
        (cd "$design" && python3 -B -m surfing.defer.example --out "$generated") ;;
    wave-generic)
        checks=(surfing/generic/prepare.py surfing/kernels/{manifest.json,reference.py})
        cp "$lab/scripts/vcs.py" "$logs/vcs.py"
        for source in "${checks[@]}"; do
            cp "$design/$source" "$logs/"
        done ;;
    wave-surfing-single-rail|wave-surfing-single-rail-dot)
        generated=build/surfing/single_rail
        prepare=surfing/single_rail/prepare.py
        if [[ $project == wave-surfing-single-rail-dot ]]; then
            generated=build/surfing/single_rail_dot
            prepare=surfing/single_rail/prepare_dot.py
        fi
        checks=("$prepare" "$generated"/{small.lib,gates.ys,gates.log})
        for output in "${sources[@]}" "${checks[@]}"; do
            [[ $(realpath -m "$design/$output") == "$design/$output" ]] || {
                echo "Linked single-rail input $output" >&2
                exit 2
            }
        done
        (cd "$design" && python3 -B "${checks[0]}" "$variant") ;;
    wave-surfing|wave-surfing-optimized)
        generated=build/surfing
        checks=(surfing/graph.py)
        if [[ $project == wave-surfing-optimized ]]; then
            generated+="/optimized/$2"
            checks+=(surfing/optimized.py surfing/prove.py)
            python3 -B "$design/surfing/optimized.py"
        else
            python3 -B "$design/surfing/graph.py"
        fi
        checks+=("$generated/tile.json") ;;
    wave-physical) checks=(build/route/parity_wave/timing.json) ;;
esac
for source in "${sources[@]}" "${checks[@]}"; do
    if [[ ! -f "$design/$source" || $(realpath "$design/$source") != "$design/$source" ]]; then
        echo "Missing or linked input $design/$source" >&2
        exit 2
    fi
done
if [[ -z $logs ]]; then
    logs=$(mktemp -d "$design/build/vcs/run.XXXXXXXX")
    echo "Local results in $logs"
fi
host=ztaylor6@best-linux.cae.wisc.edu
local_dir=$(mktemp -d)
socket=$local_dir/ssh
remote=
cae_session() {
    ssh -o BatchMode=yes -o ControlMaster=no -o ProxyCommand=false -S "$socket" "$host" "$@"
}
cleanup() {
    local code=$?
    if ((code)) && [[ ! -s "$logs/summary.log" ]]; then
        echo "CAE staging failed. Exit code $code" >"$logs/summary.log"
    fi
    if [[ "$remote" =~ ^/tmp/wavepipe\.[[:alnum:]]{8}$ ]]; then
        cae_session "rm -rf -- '$remote'" >/dev/null 2>&1 || true
    fi
    ssh -S "$socket" -O exit "$host" >/dev/null 2>&1 || true
    rm -rf -- "$local_dir"
}
trap cleanup EXIT
timeout 190s ssh -MNf -o BatchMode=yes -o ConnectTimeout=25 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 \
    -o ControlPersist=30m -S "$socket" "$host" 2>"$logs/connect.log" || {
    code=$?
    { cat "$logs/connect.log"; echo "SSH master failed before staging. Exit code $code"; } >"$logs/summary.log"
    cat "$logs/summary.log" >&2
    exit "$code"
}
remote=$(cae_session 'mktemp -d /tmp/wavepipe.XXXXXXXX')
[[ "$remote" =~ ^/tmp/wavepipe\.[[:alnum:]]{8}$ ]] || exit 1
(cd "$design" && sha256sum "${sources[@]}") >"$logs/inputs.sha256"
if ((${#checks[@]})); then
    (cd "$design" && sha256sum "${checks[@]}") >"$logs/checks.sha256"
fi
# Preserve generated logic and clock paths if the build is later regenerated.
snapshots=()
if [[ $project == wave-surfing || $project == wave-surfing-optimized ]]; then
    snapshots=("$design/$generated/tile.sv" "$design/$generated/tile.json")
elif [[ $repo == wave-lab || $repo == wave-eda || $project == wave-surfing-single-rail ||
        $project == wave-surfing-single-rail-dot ||
        $project == wave-int8-mapped || $project == wave-int8-sliced* || $project == wave-int8-fast* ||
        ( $repo == wave-array && $project == wave-fec* ) ||
        $project == wave-rv32-* ]]; then
    for source in "${sources[@]}" "${checks[@]}"; do
        snapshots+=("$design/$source")
    done
elif [[ -n $trial ]]; then
    # The SSH login can take time. Recheck the vector manifest against
    # the inputs hashed above before sending any runtime data.
    current=$(python3 "$lab/scripts/vcs.py" "$@" --sources)
    [[ $current == "$files" ]] || { echo "Gate inputs changed during staging" >&2; exit 2; }
    for source in "${sources[@]}" "${checks[@]}"; do
        if [[ $project != wave-gate || -f "$design/$trial/vectors.hex" ||
              $source == *.json || $source == *.sdf ]]; then
            snapshots+=("$design/$source")
        fi
    done
fi
# Independent generators can have the same basename. Keep the first flat
# snapshot for existing readers and store collisions under their source paths.
snapshot_paths=()
for source in "${snapshots[@]}"; do
    snapshot="$logs/${source##*/}"
    if [[ -e $snapshot ]]; then
        snapshot="$logs/inputs/${source#"$design/"}"
        mkdir -p "${snapshot%/*}"
    fi
    cp "$source" "$snapshot"
    snapshot_paths+=("$snapshot")
done
# Compress the generated syndrome networks and the wide frame traces in transit.
compression=
if [[ $project == wave-fec* ]]; then compression=z; fi
tar -c"${compression}"f - -C "$logs" inputs.sha256 -C "$lab" scripts/vcs.py -C "$design" "${sources[@]}" |
    cae_session "tar -C '$remote' -x${compression}f -"
status=0
cae_session "cd '$remote' && mkdir -p build/vcs && hostname && sha256sum --quiet -c inputs.sha256 && module load synopsys/vcs-mx/2026.03 && python3 scripts/vcs.py$arguments" \
    >"$logs/summary.log" 2>&1 || status=$?
echo "Regression exit code $status" >>"$logs/summary.log"
cat "$logs/summary.log"
# Keep compiler logs on failure and propagate the regression's exit code first.
transfer=0
cae_session "cd '$remote/build/vcs' && tar -c${compression}f - -- *.log" |
    tar -C "$logs" -x"${compression}"f - || transfer=$?
verify_inputs() {
    (cd "$design" && sha256sum --quiet -c "$logs/inputs.sha256") || return
    if [[ $project == wave-generic ]]; then
        cmp "$logs/vcs.py" "$lab/scripts/vcs.py" || return
    fi
    if ((${#checks[@]})); then
        (cd "$design" && sha256sum --quiet -c "$logs/checks.sha256") || return
    fi
    local i
    for i in "${!snapshots[@]}"; do
        cmp "${snapshots[i]}" "${snapshot_paths[i]}" || return
    done
}
postcheck() {
    verify_inputs || return
    case "$project" in
        wave-rv32-*)
            if ((${#rv32_generator[@]})); then
                (cd "$design" && "${rv32_generator[@]}" --check) || return
            fi
            (cd "$design" && python3 -B "$checker" --check "$logs" --project "$project") || return ;;
        wave-fec-gate) python3 -B "$design/pareto/fec/check.py" "$design/$trial" "$logs" || return ;;
        wave-fec-trained|wave-fec-shift)
            (cd "$design" && python3 -B "$checker" "${fec_options[@]}" --check) || return ;;
        wave-fec*)
            (cd "$design" && python3 -B "$checker" "${fec_options[@]}" --check "$logs") || return ;;
        wave-defer)
            (cd "$design" && python3 -B -m surfing.defer.example --out "$generated" --check) || return ;;
        wave-oscillator) (cd "$lab" && python3 -B reports/calibration/oscillator/check.py "$trial" "$logs") || return ;;
        wave-autoclock) (cd "$lab" && python3 -B reports/surfing/autoclock/check.py "$trial" "$logs") || return ;;
        wave-pvt) python3 -B "$design/pvt/gate/check.py" "$design/$trial" "$logs" || return ;;
        wave-closedloop) python3 -B "$design/closedloop/check_run.py" "$design/$trial" "$logs" || return ;;
        wave-strobe) python3 -B "$lab/../wave-array/calibration/strobe/check.py" "$design/$trial" "$logs" || return ;;
        wave-elastic) python3 -B "$design/gate/elastic/check.py" "$design/$trial" "$logs" || return ;;
        wave-pareto) python3 -B "$design/pareto/gate/check_depth.py" "$design/$trial" "$logs" || return ;;
        wave-gate) python3 -B "$design/gate/check.py" "$design/$trial" "$logs" || return ;;
        wave-fixtures) python3 -B "$design/gate/fixtures/check.py" "$logs" || return ;;
        wave-physical) python3 -B "$lab/scripts/verify_trace.py" "$logs" || return ;;
    esac
    verify_inputs
}
# On a failed gate simulation, keep the first bad launch alongside the simulator log.
validation=skipped
if ((transfer == 0)) && [[ $status == 0 || -n $trial ]]; then
    validation=0
    postcheck 2>&1 | tee -a "$logs/summary.log" || validation=$?
fi
echo "Log transfer exit code $transfer, validation exit code $validation" >>"$logs/summary.log"
if ((status)); then exit "$status"; fi
if ((transfer)); then exit "$transfer"; fi
exit "$validation"
