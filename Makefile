.PHONY: all broker devices test
all: broker devices
broker:
	cargo build --locked
	mkdir -p dist
	cp target/debug/elide-rex-broker target/debug/elide-rex-worker dist/
devices:
	bun scripts/build-android.ts
ifeq ($(shell uname -sm),Darwin arm64)
	bun scripts/build-ios.ts
endif
test: broker
	cargo test --locked
	python3 tests/broker.py
	bun test tests
	python3 -m unittest discover -s tests
	rex config check plugin.lua
	@for test in tests/*.lua; do lua "$$test" || exit 1; done
	./tests/rex.sh
