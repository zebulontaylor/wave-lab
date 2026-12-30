.PHONY: check replay mapped route compare vcs mapped-regions arithmetic trials continuous
check: surfing-local-tests surfing-proof binary-dot-check fast-clock-check pvt-tests pvt-proof
	$(MAKE) -C ../wave-eda check regions
	python3 -B -m unittest discover -s ../wave-physical/scripts
	python3 -B -m unittest discover -s ../wave-physical/gate
	python3 -B -m unittest discover -s ../wave-physical/boundary
	python3 -B -m unittest discover -s ../wave-physical/closedloop
	python3 -B -m unittest discover -s ../wave-physical/sensor
	python3 -B -m unittest discover -s ../wave-physical/clock
	python3 -B -m unittest discover -s ../wave-physical/clock/oscillator
	cd ../wave-physical && python3 -B -m unittest discover -s surfing
	python3 -B -m unittest discover -s ../wave-physical/equiv
	python3 -B -m unittest discover -s ../wave-physical/power
	python3 -B -m unittest discover -s scripts
	python3 -B -m unittest discover -s examples/small_hd
	python3 -B -m unittest discover -s traceview
	python3 -B -m unittest discover -s reports/arithmetic
	python3 -B -m unittest discover -s reports/calibration
	python3 -B -m unittest discover -s reports/calibration/robust/validation
	python3 -B -m unittest discover -s reports/decision
	python3 -B -m unittest discover -s reports/variation
	mkdir -p build
	(cd ../wave-array && ./formal/equiv.sh) >build/arithmetic.log
	(cd ../wave-array && ./formal/dot4cut.sh) >build/cut.log
	(cd ../wave-array && ./formal/small_hd.sh) >build/small.log
	(cd ../wave-array && ./formal/tiled.sh) >build/tiled.log
	(cd ../wave-array && yosys -s formal/dot4csa.ys) >build/csa.log
	python3 -B ../wave-array/formal/compact.py
	(cd ../wave-array && yosys -s elastic/check.ys) >build/boundary.log
	(cd ../wave-array && yosys -s elastic/storage.ys) >build/storage.log
	(cd ../wave-array && yosys -s calibration/check.ys) >build/clock.log
	(cd ../wave-array && yosys -s calibration/interleaved.ys) >build/interleaved.log
	(cd ../wave-rv32 && yosys -s formal/check.ys) >build/cpu.log
	grep 'SUCCESS!' build/arithmetic.log build/cut.log build/small.log build/tiled.log \
		build/csa.log build/boundary.log build/clock.log build/interleaved.log build/cpu.log

replay:
	$(MAKE) -C ../wave-eda replay

.PHONY: binary-dot-check fast-clock-check
binary-dot-check:
	python3 -B -m unittest discover -s examples/binary_dot
	cd examples/binary_dot && yosys -Q -T proof.ys
	cd examples/binary_dot && python3 -B ../../../wave-eda/frontend/check_wave.py binary_dot.json binary_dot.sv

fast-clock-check:
	python3 -B -m unittest discover -s ../wave-physical/clock/fast
	cd ../wave-physical && yosys -q -s clock/fast/proof.ys

.PHONY: demo demo-check calibrated calibrated-check variation-check pvt-check pvt-tests pvt-view pvt-proof
demo:
	python3 -B scripts/demo.py

demo-check:
	python3 -B scripts/demo.py --check

calibrated:
	python3 -B scripts/calibrated.py

calibrated-check:
	python3 -B reports/calibration/audit.py
	python3 -B reports/calibration/launch/check_launch.py
	python3 -B reports/calibration/example/check_example.py
	python3 -B reports/calibration/three/check_three.py

variation-check:
	python3 -B reports/variation/audit.py

.PHONY: dispersion-check dispersion-view
dispersion-check:
	@set -e; for suite in $(sort $(dir $(wildcard reports/dispersion/*/test_*.py))); do \
		python3 -B -m unittest discover -s "$$suite"; \
	done
	python3 -B reports/dispersion/dot/stimulus.py
	python3 -B reports/dispersion/schedule.py
	python3 -B reports/dispersion/check.py

dispersion-view:
	python3 -B reports/dispersion/figures.py
	python3 -B reports/dispersion/explorer/build.py

.PHONY: decision-check pareto-check pareto-view refresh-views record-views
decision-check:
	python3 -B reports/decision/check.py

pareto-check:
	python3 -B reports/pareto/build.py --check
	python3 -B -m unittest discover -s reports/pareto

pareto-view:
	python3 -B reports/pareto/build.py -o build/pareto.html

.PHONY: rv32-view rv32-view-check
rv32-view:
	python3 -B traceview/rv32/render.py

rv32-view-check:
	python3 -B -m unittest discover -s traceview/rv32

refresh-views: pareto-check pareto-view surfing-view rv32-view rv32-view-check
	python3 -B -m unittest discover -s traceview/surfing

record-views:
	python3 -B reports/pareto/build.py --record-all
	$(MAKE) refresh-views

pvt-check:
	python3 -B reports/calibration/pvt/check_pvt.py

pvt-view:
	python3 -B traceview/pvt/render.py -o build/pvt.html

pvt-proof:
	mkdir -p build
	python3 -B ../wave-array/calibration/pvt/check.py --formal >build/pvt-proof.log
	grep -E '^(PASS |SAT proof.*SUCCESS)' build/pvt-proof.log

# Isolate each circuit's imports. Several suites have their own run.py.
define circuit-tests
	@set -e; cd ../wave-physical; for suite in $(1:../wave-physical/%=%); do \
		echo "cd ../wave-physical && python3 -B -m unittest discover -s $$suite"; \
		python3 -B -m unittest discover -s "$$suite"; \
	done
endef

PVT_SUITES := $(sort $(dir $(wildcard ../wave-physical/pvt/*/test*.py)))
pvt-tests:
	$(call circuit-tests,$(PVT_SUITES))

.PHONY: surfing-check surfing-tests surfing-local-tests surfing-proof surfing-view
surfing-check:
	python3 -B reports/surfing/audit.py

surfing-tests: surfing-local-tests
	$(MAKE) -C ../wave-eda surfing-tests
	python3 -B -m unittest discover -s scripts -p 'test_surf*.py'

SURFING := ../wave-physical/surfing
SURFING_SUITES := $(sort $(dir $(wildcard $(SURFING)/*/test*.py $(SURFING)/*/*/test*.py)))

.PHONY: single-rail-check single-rail-generic-check
single-rail-generic-check:
	cd ../wave-array && python3 -B -m unittest discover -s surfing/kernels
	cd ../wave-physical && python3 -B -m unittest discover -s surfing/single_rail -p 'test_generic*.py'
	python3 -B -m unittest discover -s scripts -p 'test_vcs.py' -k generic
	cd ../wave-physical && python3 -B -m surfing.single_rail.generic_evidence --check
	cd ../wave-physical && python3 -B -m surfing.single_rail.p30_probe --check

single-rail-check:
	$(call circuit-tests,$(SURFING)/single_rail)
	cd ../wave-physical && python3 -B -m surfing.single_rail.qualification --check
	cd ../wave-physical && python3 -B -m surfing.single_rail.tile_evidence --split --check
	cd ../wave-physical && python3 -B -m surfing.single_rail.tile_evidence --split --check \
		--out surfing/single_rail/evidence/tile_split_1550.json
	cd ../wave-physical && python3 -B surfing/single_rail/evidence/estimates/sources.py

surfing-local-tests:
	cd ../wave-array && python3 -B -m unittest discover -s surfing
	$(call circuit-tests,$(SURFING_SUITES))
	python3 -B -m unittest discover -s reports/surfing
	python3 -B -m unittest discover -s traceview/surfing

surfing-view:
	python3 -B traceview/surfing/render.py $(SURFING)/tile/v1b/tile.json \
		$(SURFING)/tile/dot4.json $(SURFING)/tile/dot4_ss.json \
		$(foreach c,tt ff ss,$(SURFING)/arithmetic/traces/$(c)_ports.json) \
		$(SURFING)/arithmetic/traces/tt_links.json $(SURFING)/arithmetic/traces/tt_add2.json \
		$(SURFING)/tile/repair/dot4_ff.json $(SURFING)/tile/repair/dot4_ff_period600.json \
		$(SURFING)/tile/witness/dot4_tt_repair.json \
		$(SURFING)/optimized/traces/fanout_tt_tile_taper_wn1.15_460ps_d41.json \
		$(SURFING)/optimized/traces/fanout_tt_tile_taper_wn1.15_460ps.json \
		$(SURFING)/optimized/traces/fanout_tt_tile_taper_wn1.15_400ps_d70.json \
		$(SURFING)/lean/traces/cut2_strong_gds_tt_480_d70_s20.json \
		$(SURFING)/lean/traces/tail3_w095_inset_gds_tt_480_d70_s100.json \
		$(SURFING)/compact_rc/evidence/tile680_coupled.json $(SURFING)/compact_rc/evidence/guide640_coupled.json \
		--failure $(SURFING)/tile/dot4_ff.json --witness $(SURFING)/tile/witness/dot4_tt.json \
		$(foreach c,tt ff ss eight_tt,--macro $(SURFING)/macro/traces/$(c).json) \
		--comparison reports/surfing/comparison.json

surfing-proof:
	cd ../wave-array && python3 -B surfing/prove.py
	cd ../wave-array && python3 -B surfing/optimized.py

.PHONY: rv32-surf-models rv32-surf-proof rv32-surf-check rv32-surf-extended
rv32-surf-models:
	cd ../wave-rv32 && python3 -B tb/rv32_surf_test.py
	cd ../wave-rv32 && python3 -B surfing/exec/pulses.py --check
	cd ../wave-rv32 && python3 -B surfing/exec/test_profile.py
	cd ../wave-rv32 && python3 -B surfing/exec/prove.py

rv32-surf-proof: rv32-surf-models
	cd ../wave-rv32 && yosys -q -s formal/surf.ys
	@echo "PASS RV32 bypass and 26-step CPU proofs"

rv32-surf-check: rv32-surf-models rv32-view-check
	python3 -B -m unittest discover -s scripts -p 'test_vcs.py' -k rv32
	cd ../wave-rv32 && python3 -B surfing/exec/generate.py --refresh --check
	cd ../wave-rv32 && python3 -B surfing/exec/test_selection.py
	cd ../wave-rv32 && python3 -B surfing/dot8/core.py
	cd ../wave-rv32 && python3 -B surfing/dot8/prove.py
	cd ../wave-rv32 && python3 -B surfing/dot8/test_executor.py
	cd ../wave-rv32 && python3 -B tb/rv32_surf_dot8.py
	cd ../wave-rv32 && python3 -B surfing/control/core.py
	cd ../wave-rv32 && yosys -q -s surfing/control/prove.ys
	cd ../wave-rv32 && python3 -B surfing/cones/test_emitter.py
	cd ../wave-rv32 && python3 -B surfing/ops/core.py
	cd ../wave-rv32 && python3 -B surfing/ops/fast.py
	cd ../wave-rv32 && python3 -B -m unittest surfing.ops.test_logic
	cd ../wave-rv32 && python3 -B surfing/ops/lower.py --check
	cd ../wave-rv32 && python3 -B surfing/control_burst/generate.py
	cd ../wave-rv32 && python3 -B surfing/control_burst/usage.py
	cd ../wave-rv32 && python3 -B tb/rv32_surf_control_test.py
	cd ../wave-rv32 && python3 -B tb/rv32_surf_coverage.py
	cd ../wave-rv32 && python3 -B surfing/pc_only/stress/test_phases.py
	cd ../wave-rv32 && python3 -B surfing/pc_only/bench/check.py
	cd ../wave-rv32 && python3 -B surfing/pc_only/bench/check.py --tt
	cd ../wave-rv32 && python3 -B timing/surf/check.py
	cd ../wave-rv32 && python3 -B timing/retimed/compare.py
	cd ../wave-rv32 && python3 -B timing/dot8/check.py
	cd ../wave-rv32 && python3 -B timing/control/check.py
	cd ../wave-rv32 && yosys -q -s timing/retimed/adder.ys
	cd ../wave-rv32 && yosys -q -s timing/dot8/parallel.ys
	cd ../wave-rv32 && python3 -B surfing/physical/report.py

rv32-surf-extended: rv32-surf-check rv32-surf-proof
	cd ../wave-rv32 && python3 -B formal/retimed/prove.py --mutations
	cd ../wave-rv32 && python3 -B formal/dot8/prove.py --mutations
	cd ../wave-rv32 && python3 -B formal/control/prove.py --mutations
	cd ../wave-rv32 && python3 -B formal/ops/prove.py --mutations
	cd ../wave-rv32 && python3 -B formal/pc_only/prove.py --mutations
	cd ../wave-rv32 && python3 -B formal/pc_board/prove.py --mutations

.PHONY: surfing surfing-vcs surfing-optimized-vcs surfing-add2 surfing-dot4 surfing-tile
surfing:
	python3 -B scripts/surf_demo.py

surfing-vcs:
	./scripts/cae.sh wave-surfing

surfing-optimized-vcs:
	./scripts/cae.sh wave-surfing-optimized staggered
	./scripts/cae.sh wave-surfing-optimized fanout
	./scripts/cae.sh wave-surfing-optimized fused

# Keep raw traces separate and serialize access to the shared model cache.
surfing-add2: circuit = surfing/arithmetic/add2.py --quick
surfing-dot4: circuit = surfing/tile/run.py dot4
TILE_VARIANT ?= v1b
surfing-tile: circuit = surfing/tile/run.py tile --variant $(TILE_VARIANT)
surfing-add2 surfing-dot4 surfing-tile:
	@set -e; cd ../wave-physical; mkdir -p build/surfing; \
		out=$$(mktemp -d "$$PWD/build/surfing/$(@:surfing-%=%).XXXXXXXX"); \
		echo "Transistor simulation in $$out"; \
		flock build/surfing/spice.lock python3 -B $(circuit) --out "$$out"

continuous:
	@test -n "$(LOGS)" && test -n "$(FIXTURES)" || { echo 'Set LOGS and FIXTURES to the two CAE run directories.' >&2; exit 2; }
	$(MAKE) -C ../wave-eda/replay cuda
	python3 -B ../wave-eda/replay/continuous.py --logs "$(LOGS)" --fixture-logs "$(FIXTURES)" \
		$(if $(TRIAL),--trial "../wave-physical/build/gate/$(TRIAL)") \
		$(if $(CAPACITY),--capacity "$(CAPACITY)") --cuda --output "build/continuous$(if $(TRIAL),_$(TRIAL)).json"

mapped-regions:
	$(MAKE) -C ../wave-eda mapped-regions

mapped:
	cd ../wave-physical && python3 scripts/screen.py --guard-ps 20
	cd ../wave-physical && python3 scripts/screen.py --design parity --guard-ps 20
	python3 -B scripts/compare.py --output build/mapped.json

route: mapped
	cd ../wave-physical && route/run.sh && route/run.sh --design parity
	cd ../wave-physical && python3 scripts/screen.py --routed --guard-ps 20
	cd ../wave-physical && python3 scripts/screen.py --design parity --routed --guard-ps 20
	$(MAKE) compare

compare:
	python3 -B scripts/compare.py --routed --output build/routed.json

arithmetic:
	python3 -B reports/arithmetic/replay.py

trials:
	python3 -B reports/arithmetic/replay.py --capture build/trials

vcs:
	./scripts/cae.sh wave-array
	./scripts/cae.sh wave-array-elastic
	./scripts/cae.sh wave-small
	./scripts/cae.sh wave-tiled
	./scripts/cae.sh wave-clock
	$(MAKE) surfing-vcs
	./scripts/cae.sh wave-rv32
	./scripts/cae.sh wave-fixtures

.PHONY: gate
gate:
	cd ../wave-physical && python3 gate/export.py
	./scripts/cae.sh wave-physical

# RS(544,514) workloads. Run each Python suite with its own module search path.
.PHONY: fec-check fec-view fec-vcs-smoke fec-vcs fec-vcs-pulses fec-annex
fec-check:
	python3 -B -m unittest discover -s scripts -p test_vcs.py -k fec
	set -e; cd ../wave-array; for bench in reference decoder bench key eval rx pulses channel; do \
		python3 -B -m unittest discover -s surfing/fec/$$bench; \
	done
	cd ../wave-array && yosys -q -s surfing/fec/key/product.ys
	cd ../wave-array && yosys -q -s surfing/fec/key/schedule.ys
	cd ../wave-array && yosys -q -s surfing/fec/rx/queue.ys
	cd ../wave-array && python3 -B surfing/fec/bench/evidence.py
	cd ../wave-array && python3 -B surfing/fec/channel/sweep.py
	cd ../wave-array && python3 -B surfing/fec/pulses/replay.py
	cd ../wave-array && python3 -B surfing/fec/eval/products/equivalence.py
	python3 -B reports/fec/schedule.py --check
	python3 -B reports/fec/evidence.py
	python3 -B -m unittest discover -s reports/fec

fec-view:
	python3 -B reports/fec/render.py

fec-annex:
	cd ../wave-array && python3 -B surfing/fec/channel/markers.py --fetch

fec-vcs-smoke:
	./scripts/cae.sh wave-fec smoke

# Each CAE run stages a fresh snapshot, including the generated test vectors.
FEC_RTL_TARGETS = wave-fec-bank wave-fec-fold wave-fec-key wave-fec-key4 wave-fec-eval wave-fec-products \
                  wave-fec-tx wave-fec-tx-group4 wave-fec-rx wave-fec-rx-key4 wave-fec-link wave-fec-striped wave-fec-channel
FEC_PULSE_TARGETS = wave-fec-tx-pulses wave-fec-rx-pulses wave-fec-rx-projected wave-fec-products-rx \
                    wave-fec-roundtrip wave-fec-roundtrip-projected wave-fec-link-projected
.PHONY: fec-vcs-all wave-fec wave-fec-pulses $(FEC_RTL_TARGETS) $(FEC_PULSE_TARGETS)
wave-fec wave-fec-pulses $(FEC_RTL_TARGETS) $(FEC_PULSE_TARGETS):
	./scripts/cae.sh $@

fec-vcs: fec-annex
	./scripts/cae.sh wave-fec full
	set -e; for job in $(FEC_RTL_TARGETS); do ./scripts/cae.sh $$job; done

fec-vcs-pulses: fec-annex
	./scripts/cae.sh wave-fec-pulses full
	set -e; for job in $(FEC_PULSE_TARGETS); do ./scripts/cae.sh $$job; done

fec-vcs-all: fec-vcs fec-vcs-pulses

.PHONY: fec-transfer
fec-transfer:
	cd ../wave-eda && OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -B -m unittest surfing.transfer.fec.test_fec

# Isolate generated RTL from the CAE staging directory.
.PHONY: fec-proof
fec-proof:
	set -e; cd ../wave-array; tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
		python3 -B surfing/fec/syndrome/generate.py --out "$$tmp/coefficients"; \
		python3 -B surfing/fec/eval/generate.py --out "$$tmp/build/fec/eval"; \
		python3 -B surfing/fec/syndrome/prove.py --syndrome "$$tmp/coefficients" --eval "$$tmp/build/fec/eval"; \
		python3 -B surfing/fec/eval/products/generate.py --out "$$tmp/build/fec/products"; \
		ln -s "$$PWD/surfing" "$$tmp/surfing"; \
		cd "$$tmp"; yosys -q -s surfing/fec/eval/products/prove.ys
	cd ../wave-array && python3 -B surfing/fec/encoder/prove.py
	cd ../wave-array && python3 -B surfing/fec/encoder/group4/prove.py
	cd ../wave-array && python3 -B surfing/fec/fold/prove.py
	cd ../wave-array && yosys -q -s surfing/fec/key/interleaved/schedule.ys
	cd ../wave-array && yosys -q -s surfing/fec/rx/dispatch.ys

.PHONY: int8-check int8-ppa int8-sliced-ppa int8-fast-ppa
int8-check:
	mkdir -p build
	cd ../wave-array && yosys -s formal/int8/check.ys > ../wave-lab/build/int8-proof.log
	cd ../wave-array && yosys -s formal/int8/sliced.ys > ../wave-lab/build/int8-sliced-proof.log
	cd ../wave-array && yosys -s formal/int8/fast.ys > ../wave-lab/build/int8-fast-proof.log
	cd ../wave-physical && python3 -B -m unittest int8.test_pulses int8.test_transient int8.test_power int8.test_pair int8.test_overlap
	python3 -B reports/int8/compare.py
	python3 -B reports/int8/compare.py --dir reports/int8/sliced
	python3 -B reports/int8/compare.py --dir reports/int8/fast24

int8-ppa:
	python3 -B reports/int8/rebuild.py

int8-sliced-ppa:
	python3 -B reports/int8/rebuild.py --sliced

int8-fast-ppa:
	python3 -B reports/int8/rebuild.py --fast24

.PHONY: ws4-check ws4-vcs
ws4-check:
	mkdir -p build
	cd ../wave-array && yosys -s formal/ws4/check.ys > ../wave-lab/build/ws4-proof.log
	../wave-array/formal/ws4/mesh.sh > build/ws4-mesh.log
	grep 'SUCCESS!' build/ws4-proof.log
	grep -E 'Checking [124]x|Status:' build/ws4-mesh.log

ws4-vcs:
	@set -e; for variant in group1 group2 group4 pipe1 pipe2 pipe4; do \
		./scripts/cae.sh wave-ws4 $$variant; \
	done

.PHONY: waveflow-check
waveflow-check: export PYTHONPATH := $(CURDIR)/build/waveflow-deps:$(PYTHONPATH)
waveflow-check:
	python3 -B -m unittest discover -s scripts -p 'test_wave*.py'
	python3 -B -m unittest discover -s scripts -p 'test_vcs.py'
	cd ../wave-eda && python3 -B -m unittest discover -s balance
	cd ../wave-eda && python3 -B -m unittest discover -s calibration
	cd ../wave-eda && python3 -B -m unittest discover -s variation
	cd ../wave-physical && python3 -B -m unittest discover -s scripts
	cd ../wave-physical && python3 -B -m unittest discover -s gate
	cd ../wave-physical && python3 -B -m unittest strobe.test_strobe strobe.integrate.test_integrate
	python3 -B reports/waveflow/check.py
	python3 -B reports/waveflow/variation/check.py
	$(MAKE) wave-width-check

.PHONY: wave-width-check
wave-width-check:
	$(MAKE) -C ../wave-eda/replay cpu
	cd ../wave-eda && python3 -B -m unittest discover -s width -t .
	python3 -B reports/wave_width/check.py
