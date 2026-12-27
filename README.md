# Elide for Rex

Run Elide in a Superlogical Rex pane, inspect live results and open project tools from the command palette. This is an internal development preview. [Runtime parity tracker](https://github.com/elide-dev/runtime/issues/4558) · [Component renderer proposal](https://github.com/elide-dev/components/issues/237)

## Try it

Use Python 3.11 or newer, Rex and Elide on a Unix host. From this checkout, in a Rex pane, run

```sh
export PATH="$PWD:$PATH"
elide-rex help test
```

In an Elide project try `elide-rex test`, `elide-rex build`, `elide-rex serve .` or `elide-rex repl`. Use the runtime's shortcuts, Page Up and Page Down to scroll, Ctrl+N and Ctrl+P to highlight controls, and Enter to activate one. Ctrl+] disconnects the foreground view. Redirected commands pass through to Elide. Use `--surface=off` on commands that support it for a plain interactive terminal.

The wrapper asks the runtime for a screen view over its private PTY. It reads the structured frames Elide already emits for Tern, reports its own identity as Rex and draws a text layout. It forwards program status (OSC 7501). The Tern app is unnecessary. Running `elide` directly continues to use Elide's normal terminal behavior.

## Register Rex actions

Put this checkout on the login shell PATH so new windows can run `elide-rex`. Copy `plugin.lua` and `elide_board.lua` beside your Rex configuration. For the default location, from this checkout run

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
| 1.1.0-preview.4 | Elide · Live workspace | A Lua block with a five-second broker summary, keyboard selection and action splits. Use j/k, Enter and r. Requires the broker. |

## Build the helpers

Check out `elide-dev/runtime` at the revision in [.elide-revision](.elide-revision) or a compatible revision beside this checkout as `../elide`. The Cargo workspace links its project-session and embed-host crates. Use rustup, Cap'n Proto, Bun and, for iOS, Xcode on Apple Silicon.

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
| `elide-rex notebook [language]` | Start the embedded notebook using an extracted SDK at `ELIDE_REX_SDK`. |
| `elide-rex source FILE` | Open a project file in VISUAL, EDITOR or vi. |
| `elide-rex diagnostics < build.log` | Group compiler diagnostics by file and print source links. Requires Lua. |
| `elide-rex link 'elide://help?topic=test'` | Route an explicit link through the shared parser. Review the target before running build or debug links. |
| `elide-rex compose FILE.kt` | Print a private local preview URL with a runtime offering `tern compose open`. Keep the URL private. |
| `elide-rex android --help`, `elide-rex ios --help` | Manage devices and inspect display options. Mirroring requires a compatible graphics and input path. |

Set `ELIDE_RUNTIME` to choose an executable. Broker data defaults to `~/.local/state/elide-rex`. Set `ELIDE_REX_STATE` to a private directory to isolate sessions. Older runtimes use a compatibility socket link in that directory.

## Scope and limitations

The [Tern source revision](https://github.com/elide-dev/tern/tree/1e3dcca9367e16b7d83645aa75d4883b751aeae2) supplies the MIT-licensed broker, worker, mobile tools, model helpers and tests. See [notices](third_party/README.md). Runtime-specific commands depend on the installed Elide version. Elide 1.6.3 lacks Compose.

The adapter handles one active screen, basic text, lists, stats, tables, buttons and incremental updates. Rich charts, image blobs, native editing, embedded web content, inline scrollback and host-specific navigation remain incomplete. Some controls can appear without a working host action. Source, hover, device and buffer models have unit tests. Rex editor overlays, automatic device routing, widget parity and agent UI integration still need host adapters. Device hardware, SDK evaluation and graphical mirroring require separate validation.

See the [feature map](docs/features.md) for remaining work.
