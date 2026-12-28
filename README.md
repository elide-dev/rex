# Elide for Rex

Run Elide in a [Rex](https://www.superlogical.com/rex) pane, inspect live results and open project tools from the command palette. This preview targets Apple Silicon Macs. [Releases](https://github.com/elide-dev/rex/releases) · [Feature map](docs/features.md)

## Install

Install Rex and Elide first. Use a local Rex terminal on an Apple Silicon Mac with macOS 14 or later. The nightly bundles the adapter, its Python and Lua runtimes, the broker, the worker and device helpers.

```sh
curl -fsSL https://raw.githubusercontent.com/elide-dev/rex/main/scripts/install.sh | sh
```

Choose **Elide · Choose action…** in the palette. For the command line, put `$HOME/.local/bin` on PATH and try `elide-rex help test`. Running `elide` directly keeps its usual behavior.

The installer downloads [the nightly archive](https://github.com/elide-dev/rex/releases/tag/nightly), checks SHA256SUMS and runs setup. The preview is ad hoc signed and has no Apple notarization. To inspect the installer, choose a specific release or defer reloading Rex, download the script first.

```sh
curl -fsSLo install.sh https://raw.githubusercontent.com/elide-dev/rex/main/scripts/install.sh
sh install.sh nightly --no-reload
rex config reload
```

Replace `nightly` with a published version tag to pin a build. Run the installer again to upgrade. It places releases under `$XDG_DATA_HOME/elide-rex` (default `~/.local/share/elide-rex`), links `~/.local/bin/elide-rex`, and registers three Lua modules alongside the Rex config. It respects `REX_CONFIG` and `XDG_CONFIG_HOME`. Configuration is checked before reload. On failure setup restores the previous launcher and configuration. Run `~/.local/bin/elide-rex uninstall` to remove the managed files and registration. Project state is preserved.

## Try it

In an Elide project try `elide-rex test`, `elide-rex build`, `elide-rex serve .` or `elide-rex repl`. Use the runtime's shortcuts, Page Up and Page Down to scroll, Ctrl+N and Ctrl+P to highlight controls, and Enter to activate one. Ctrl+] disconnects the foreground view. Redirected commands pass through to Elide. Use `--surface=off` on commands that support it for a plain interactive terminal.

The wrapper asks the runtime for a screen view over its private PTY. It reads the structured frames Elide already emits for Tern, reports its own identity as Rex and draws a text layout. It forwards program status (OSC 7501). The Tern app is unnecessary. Running `elide` directly continues to use Elide's normal terminal behavior.

## Interactive reports in the checkout

Run `make graphics` once with npm and Python 3.11+ available. Use the absolute path to this checkout's `elide-rex` in a Rex pane. The packaged launcher continues to use the terminal layout. The optional local Chromium renderer uses the pane's reported pixel dimensions and light or dark appearance. Set `ELIDE_REX_GRAPHICS=0` for terminal cells or override appearance with `ELIDE_REX_THEME=light` or `dark`. Run `make test-graphics` for the browser tests.

Run `make bench-graphics` to time hover, keyboard focus, text updates and scrolling at two Retina pane sizes. Each measurement includes 60 changed frames after warmup, through PNG encoding and Kitty command generation. To include terminal writes, run `PYTHONPATH=. .dev/graphics/bin/python3 scripts/bench_graphics.py --tty-log timings.txt` in a dedicated Rex pane. The benchmark uses fixed geometry and briefly occupies the alternate screen. Neither mode measures presentation on the physical display.

- **Help** supports topic search with /, clickable sections and Markdown tables. Use j/k or Space to scroll.
- **Project info** opens member projects and previews files. **Resolved manifest** runs `elide project export --format=json` in the selected root. **Build tasks** opens Elide's task view.
- **Tests** shows results, expandable failure details and run activity. Press c to run with coverage. Hover or select a file on the map, or switch to the file list. Output links preview the active run's TAP, runner log and coverage JSON up to 2 MiB each.
- **Source actions** offer Edit in a Vim split, GitHub when a tracked file has a supported GitHub origin, the configured editor and VS Code. Ctrl+O keeps the source inspector.
- **Run**, **Build**, **Install**, **Toolchains** and **Debug** use Elide's interactive surface when available. Inline or redirected output stays in the terminal. Use `elide-rex trace FILE` for a zoomable flame chart.

## Native Serve block

Use **Elide · Serve directory** in Rex or run `rex block new dev.elide.serve '{"dir":"/absolute/path/to/public","port":"8080"}'`. The block serves the directory on loopback, consumes Elide's request events and retains 200 requests and log lines. Tab switches focus, j/k scroll, Esc resumes live updates, s stops and r restarts. Closing the block stops the process. The Rex command timeout is 24 hours. Direct `elide-rex serve .` uses the terminal dashboard by default.

For optional local MCP navigation, configure a stdio client to run `uv run /path/to/scripts/serve_mcp.py block:ID` using the Serve block ID from `rex block list`. The agent requests navigation, a grants it and any local key takes it back. The lease expires after 30 seconds of inactivity. The bridge reports aggregate counts and selection, and can move focus. Server lifecycle controls remain local.

## From a failed test to source

With the packaged adapter, run `elide-rex test --coverage` in a project. Select a failing test with the arrow keys. Press **Ctrl+O** to open the first source location with a column, or use **Ctrl+N** and **Enter** to choose an individual link. Rex opens a split beside the results. The adapter checks the project root and resolves symlinks before opening a file.

- **Inspect source** marks covered lines with `+`, missed lines with `-`, partial branches with `~` and build findings with `!`. Use `[` and `]` for missed or partial lines, `n` and `N` for findings, and the left and right arrows to pan. Press `e` to edit using your configured editor, `r` to reload and `q` to return.
- **Browse coverage** opens the most recently modified coverage report in `.dev/reports/tests/tern`. Choose a file and press Enter to jump to its first missed line. Counts come from the report. The inspector hides coverage marks when the runtime supplied no source identity or the digest no longer matches. Build findings come from the latest build report and can be older than the file.
- **Watch paused source** follows the shared debugger without requesting control. It shows the selected frame, breakpoint markers and available locals. Press `p` to return to the paused line. Resume clears the values. The viewer never requests evaluation.

## Workspace panels

On Rex 1.1.0-preview.4, open **Elide · Live workspace**. Press a letter to change panels. Use j/k to move, Enter to open a split, / to filter, [ and ] for pages, r to refresh and h to go home. The workspace, live tests and debugger refresh every five seconds. A selection in the preview block opens alongside it. On stable Rex use the palette or the commands below. The stable picker hands its pane to the selected command.

| Key | Command on either version | What to look for |
| --- | --- | --- |
| f | `elide-rex browse files` | Inspect with Enter, edit with e or preview a Kotlin file with p. |
| t | `elide-rex browse tests` | Generate a JSON report with the first action. Browse suites and timings, then press u to rerun a file. |
| l | `elide-rex browse live` | Review broker test runs and their output. The first item opens the project controls. |
| c | `elide-rex browse coverage` | Open a file at its first miss from the selected report. |
| b | `elide-rex browse build` | Build with a JSON report, inspect compiler findings and compare task timing. |
| d | `elide-rex browse debug` | See stopped frames and cached values or open debugger controls. |
| a / i | `elide-rex browse android` or `elide-rex browse ios` | Enter opens a display where available. Press u on a running target to deploy by serial or simulator UDID. Physical iOS devices are informational. |
| x | `elide-rex trace FILE` | Browse project-local Chrome trace JSON or OTLP JSON spans on a common time axis. |

The file picker lists up to 3,000 source paths and skips hidden, generated and dependency directories. Reports and traces must be UTF-8 JSON within the project, up to 16 MiB. Trace files may also use gzip with a .gz suffix and the same expanded size limit. Use `elide-rex panel files` for a JSON page or see [project tools](docs/protocol.md#project-tools-for-local-agents) for scoped automation. A test rerun executes project code.

**Editing.** `elide-rex edit FILE [LINE [COLUMN]]` starts Vim or Neovim with user configuration and modelines disabled. It adds Pkl highlighting and signs for measured coverage and build diagnostics. Signs clear after a change. Use / to search, u to undo, :w to save and :q to close. The original `source` command uses your preferred editor.

**Compose.** Set `ELIDE_REX_KOMODO` to an absolute Komodo editor launcher path with its bundled Compose compiler plugin. Use JDK 17+ and optionally set `ELIDE_REX_JAVA` to its Java executable. Open a saved Kotlin file with `elide-rex preview FILE.kt`. The terminal gallery renders the local service's PNG frames in true color. Use j/k to select a card, r to refresh, WASD to aim on live cards, Space to tap and q to stop. The separate `compose` command prints a private session URL for an external browser.

For static scrollback on exit use `elide-rex test --surface=inline`, or set `ELIDE_REX_SURFACE=inline` for commands supporting flow views. The live view uses the alternate screen. After the command finishes the terminal retains a plain snapshot and the wrapper returns the original exit status.

## Run from source

For development, use Python 3.11 or newer, Lua 5.4 or newer and Rex. For Compose gallery support, install PyPNG and websockets from `scripts/requirements.txt` in your virtual environment. Put this checkout on the login shell PATH so new windows can run `elide-rex`. If you are using the packaged installer, skip this manual configuration. Otherwise copy `plugin.lua` and `elide_board.lua` beside your Rex configuration. For the default location, from this checkout run

```sh
config="${XDG_CONFIG_HOME:-$HOME/.config}/rex"
mkdir -p "$config"
cp -i plugin.lua "$config/elide_actions.lua"
cp -i elide_board.lua "$config/elide_board.lua"
```

Add `require("elide_actions")` once to that directory's `init.lua`. Check with `rex config check`, then run `rex config reload`. Choose **Elide · Choose action…** in the palette. Remove the require and reload to disable the integration.

| Server | Entry point | Behavior |
| --- | --- | --- |
| 1.0.1 | Elide · Open workspace | A shell beside project information. The other actions open individual command panes. |
| 1.1.0-preview.4 | Elide · Live workspace | A Lua block with project panels, a broker summary and action splits. Session features require the broker. |

## Build the helpers from source

Building the native helpers requires access to the private runtime repo. Check out `elide-dev/runtime` at the revision in [.elide-revision](.elide-revision) or a compatible revision beside this checkout as `../elide`. The Cargo workspace links its project-session and embed-host crates. Use rustup, Cap'n Proto, Bun and, for iOS, Xcode on Apple Silicon.

```sh
make broker
make devices
make test
```

Tests also use Lua 5.4, jq, Elide and Rex. The smoke test starts a temporary Rex server. Two Android skin tests require the corresponding SDK skins. For native embedding acceptance use `python3 tests/broker.py --sdk /path/to/sdk`.

| Command | Purpose |
| --- | --- |
| `elide-rex tests [file]` | Attach to project results. Supply a file to start a run or press r in the view. |
| `elide-rex debug [file]` | Open the shared debugger. |
| `elide-rex summary` | Return a JSON project snapshot with test totals and debugger state. |
| `elide-rex broker` | Submit a [broker request](docs/protocol.md) on stdin. |
| `elide-rex notebook [language]` | Start the embedded notebook using an extracted SDK at `ELIDE_REX_SDK`. Run `elide-rex sdk` to check evaluator availability. |
| `elide-rex coverage [--json]` | Browse measured files or pipe exact totals and file counts into another tool. |
| `elide-rex inspect FILE [LINE [COLUMN]]` | View annotated source. Redirect stdout for numbered text. |
| `elide-rex paused` | Follow the project debugger in another terminal. |
| `elide-rex source FILE` | Open a project file in VISUAL, EDITOR or VS Code. |
| `elide-rex diagnostics < build.log` | Group compiler diagnostics by file and print source links. Uses bundled Lua. |
| `elide-rex link 'elide://help?topic=test'` | Route an explicit link through the shared parser. Review the target before running build or debug links. |
| `elide-rex compose FILE.kt` | Print a private local preview URL with a runtime offering `tern compose open`. Keep the URL private. |
| `elide-rex android --help`, `elide-rex ios --help` | Manage devices and inspect display options. Mirroring requires a compatible graphics and input path. |

Set `ELIDE_RUNTIME` to choose an executable. Broker data defaults to `~/.local/state/elide-rex`. Set `ELIDE_REX_STATE` to a private directory to isolate sessions. Older runtimes use a compatibility socket link in that directory.

## Scope and limitations

The [Tern source revision](https://github.com/elide-dev/tern/tree/1e3dcca9367e16b7d83645aa75d4883b751aeae2) supplies the MIT-licensed broker, worker, mobile tools, model helpers and tests. See [notices](third_party/README.md). Runtime-specific commands depend on the installed Elide version. Elide 1.6.3 lacks Compose.

The adapter draws one active screen at a time. Server latency uses a peak-preserving text chart in wide panes. Selectable runtime charts, general image blobs, embedded web content and some host actions remain incomplete. Inline snapshots are static. Deployment requires explicit target selection. Persistent device ownership, full widget parity and native agent UI remain open. Hardware mirroring and a full Compose project need separate validation. SDK language availability varies by build.

See the [feature map](docs/features.md) for remaining work and [distribution guide](docs/distribution.md) for release details.
