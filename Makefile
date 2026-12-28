.PHONY: all broker devices test test-unit test-public package
TAG ?= nightly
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
.PHONY: graphics test-graphics bench-graphics
graphics:
	npm install --prefix .dev/graphics/fonts --ignore-scripts --no-audit --no-fund @fontsource-variable/geist@5.3.1 @fontsource-variable/google-sans-flex@5.3.5 @fontsource-variable/inter@5.3.2 @fontsource-variable/jetbrains-mono@5.3.1
	python3 -m venv .dev/graphics
	.dev/graphics/bin/python3 -m pip install playwright==1.66.0 pygments==2.19.2 markdown-it-py==4.0.0 pypng==0.20220715.0 websockets==17.0
	.dev/graphics/bin/python3 -m playwright install --only-shell chromium
bench-graphics:
	PYTHONPATH=. .dev/graphics/bin/python3 scripts/bench_graphics.py
test-graphics:
	ELIDE_REX_TEST_GRAPHICS=1 .dev/graphics/bin/python3 -m unittest discover -s tests -p 'test_graphics.py'
test-public:
	bun test tests
	python3 -m unittest discover -s tests
	@for test in tests/*.lua; do lua "$$test" || exit 1; done
	sh -n scripts/install.sh
	bash -n scripts/publish.sh
test-unit: broker
	cargo test --locked
	python3 tests/broker.py
	$(MAKE) test-public
test: test-unit
	rex config check plugin.lua
	./tests/rex.sh
package: devices
	test "$$(git -C ../elide rev-parse HEAD)" = "$$(cat .elide-revision)"
	RUSTFLAGS="--remap-path-prefix=$$HOME=~" cargo build --release --locked
	python3 -m venv .dev/release/venv
	.dev/release/venv/bin/python -m pip install -r scripts/requirements.txt
	.dev/release/venv/bin/python scripts/package.py --tag "$(TAG)"
