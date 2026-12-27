# Distributing Elide for Rex

The public repository produces a macOS arm64 archive, `elide-rex-macos-arm64.tar.gz`, and a `SHA256SUMS` file. The archive contains one `elide-rex/` directory. Its `version.json` records the Rex commit, runtime source revision, version, platform and broker protocol. The Elide executable and embedded notebook SDK are installed separately.

## Release process

The public CI job runs `make test-public` for pushes and pull requests. It needs no runtime credentials. The Release workflow runs only from `main` in this repository. The GitHub `release` environment permits only the `main` branch. Its secret `ELIDE_RUNTIME_DEPLOY_KEY` holds a read-only deploy key for the runtime checkout. The sparse checkout uses the commit in `.elide-revision` and disables persisted credentials. Never include the private checkout, runner state or configuration in release files.

Each successful push to main updates the rolling `nightly` prerelease. To cut a version, run the Release workflow from main with a new tag such as `v0.1.0-preview.1`. Tags with a prerelease suffix are marked as previews. Existing versioned assets are never overwritten. Use the installer with a previous tag to roll back.

## Local verification

Start with a sibling runtime checkout at the exact revision in `.elide-revision`, an Apple Silicon Mac, Rust via rustup, Cap’n Proto, Xcode, Bun, Python with venv, Lua and Rex.

```sh
make test
make package
(cd dist/release && shasum -a 256 -c SHA256SUMS)
tests/test_package.sh
```

The archive includes a PyInstaller application and a Lua interpreter built from a checksum-pinned source archive. The package smoke test exercises installation into an isolated home, update, invalid-config rollback, the command palette, diagnostics, helper startup and removal. The release workflow runs unit and package tests. Live Elide integration tests require a local runtime.

## Consumer contract

For a pinned install, download both files from `https://github.com/elide-dev/rex/releases/download/<tag>/`, verify the archive against the matching SHA-256 entry, then extract it into a temporary directory. Run the extracted `elide-rex/elide-rex setup` on the same host as Rex. Pass `--no-reload` if another tool owns the reload. Check the exit status before deleting the temporary directory. Setup copies all required files. Invoke the installed `elide-rex uninstall` to remove it. Neither operation removes project reports.

## Additional integration checks

Run `tests/preview.sh` with a preview Rex CLI on PATH for the Lua workspace and split test. Run `tests/notebook.sh` with an absolute `ELIDE_REX_SDK` path and an SDK whose first two evaluators are JavaScript and CEL. It accepts the packaged launcher path as its first argument. Both tests use temporary Rex servers.

The packaged gallery test starts a local WebSocket fixture, checks PNG rendering in a PTY, then verifies refresh and stop. It runs from the release virtual environment. Compiling real Kotlin previews also requires an Android project, a Komodo editor bundle and JDK 17+.
