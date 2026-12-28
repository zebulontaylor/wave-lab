.PHONY: check replay mapped route compare vcs
check:
	$(MAKE) -C ../wave-eda check regions
	python3 -B -m unittest discover -s ../wave-physical/scripts
	python3 -B -m unittest discover -s scripts
	mkdir -p build
	(cd ../wave-array && ./formal/equiv.sh) >build/arithmetic.log
	(cd ../wave-array && yosys -s elastic/check.ys) >build/boundary.log
	(cd ../wave-rv32 && yosys -s formal/check.ys) >build/cpu.log
	grep 'SUCCESS!' build/arithmetic.log build/boundary.log build/cpu.log

replay:
	$(MAKE) -C ../wave-eda replay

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

vcs:
	./scripts/cae.sh wave-array
	./scripts/cae.sh wave-rv32

.PHONY: gate
gate:
	cd ../wave-physical && python3 gate/export.py
	./scripts/cae.sh wave-physical
