# Roblox Luau Playground + QA tester

This repository is two beginner-friendly tools that live together:

1. **Roblox Luau Playground** — the browser page you already know. Open `index.html` (GitHub Pages serves this file at the same URL as before). Write Luau, press Run, and see a simple 3D view. No install required.
2. **Roblox QA** — a local game checker. Point it at a `.rbxlx` place or a Rojo project, click **Run Check**, and read a PASS / PASS_WITH_WARNINGS / FAIL verdict. It never publishes, never needs an AI service, and never needs an API key.

Owner: Kendell (`swaglord0943`). Audience: people learning Roblox / Luau, including on a Windows PC.

## Screenshots

The Playground is the site home page (`index.html`).

Sample QA output from `roblox-qa check sample --mode full`:

![Sample phone HUD mockup](docs/screenshots/qa-hud-phone.png)

![Sample HUD overview](docs/screenshots/qa-hud-overview.png)

![Sample squad play-test still](docs/screenshots/qa-squad-still.jpg)

The QA GUI is a local page with the same dark look: pick a game, choose Smoke or Full, watch the live log, then read the verdict, blockers, HUD screenshots, and gamepad results.

![QA GUI after a sample smoke check](docs/screenshots/qa-gui.png)

## What stays the same

- GitHub Pages still serves the Playground from **`index.html`** at the repo root.
- Do not rename or replace that file if you want the public page to keep working.

## Install the QA tester

You need **Python 3** and an internet connection the first time (to download the official Luau CLI).

### Windows

1. Install Python from [python.org](https://www.python.org/downloads/). Tick **Add python.exe to PATH**.
2. Double-click **`setup.bat`** in this folder.
3. Double-click **`start-gui.bat`**. Your browser opens the QA page.

### macOS / Linux

```bash
chmod +x setup.sh start-gui.sh bin/roblox-qa roblox-qa/roblox-qa
./setup.sh
./start-gui.sh
```

Setup creates `roblox-qa/.venv`, installs Pillow, and downloads `luau` / `luau-compile` from the official [Luau GitHub releases](https://github.com/luau-lang/luau/releases) into `roblox-qa/.tools/bin`.

Optional tools are used when present and skipped with a note when missing: **selene**, **luau-lsp**, **ffmpeg**, **rojo**.

## GUI usage

1. Start the GUI (`start-gui.bat` or `./start-gui.sh`).
2. Paste the path to your `.rbxlx`, click **Upload .rbxlx**, or click **Use sample game**.
3. Choose **Smoke** (fast) or **Full** (adds the AI squad play-test still + video).
4. Click **Run Check**.
5. Read the verdict:
   - **PASS** — no blockers or warnings
   - **PASS_WITH_WARNINGS** — playable, but something should be reviewed
   - **FAIL** — at least one blocker
6. Open **REPORT.md** for the full write-up. Previous runs are listed at the bottom.

The GUI is a small local web server (`127.0.0.1`). It is not an `.exe`, `.apk`, or Electron app.

## CLI usage

Windows (from the repo folder):

```bat
roblox-qa.bat check sample
roblox-qa.bat check C:\path\to\Game.rbxlx
roblox-qa.bat check C:\path\to\rojo-project --mode full
roblox-qa.bat gui
```

macOS / Linux:

```bash
./bin/roblox-qa check sample
./bin/roblox-qa check path/to/Game.rbxlx
./bin/roblox-qa check path/to/rojo-project --mode full
./bin/roblox-qa gui
```

Results go to `<game folder>/qa-runs/<name>-<mode>-<time>/` unless you pass `--out`.

The older flags still work: `roblox-qa --project <dir> --rbxlx <file> --out <dir> --mode smoke`.

Save places from Studio as **`.rbxlx`** (XML). Binary **`.rbxl`** is not supported yet.

## What each check means

| Check | What it looks for |
|---|---|
| Scripts compile | Luau syntax errors (`luau-compile`) |
| Config keys | Scripts reading Config fields that do not exist |
| Read-only writes | Assigning properties Roblox does not allow at runtime |
| Remote contract | Client fires with no matching remote / listener |
| Asset & badge IDs | Placeholder or malformed ids |
| Performance linter | Phone-unfriendly loops, physics, huge GUIs |
| Shop & monetization | Pass/product ids, ProcessReceipt, shop prices, grant paths |
| Boot + joins | Server starts and two players join with no runtime errors |
| Remote fuzz | Bad arguments that crash the server or leak admin data |
| DataStore test | Save/load, corrupted profiles, outage without wiping data |
| UI audit | HUD overflow / overlap at phone portrait, phone landscape, desktop |
| Gamepad / PS5 | Controller focus, tab cycle, Circle closes the modal |
| Exploit fuzz | Hostile remote payloads from a non-admin |
| Race test | Four players hitting prompts / shops on the same tick |
| AI squad play-test | Scripted bots Kai, Rook, Sage, Wren walk the map (Full mode) |
| Soak / leak | Instances or connections that grow over a long session |
| Typecheck | selene + luau-lsp when those tools are installed |

A **GO** in `prepublish_gate.txt` is a QA result, not permission to publish.

## Limitations

- The runtime is a **headless Luau simulator**, not Roblox Studio. Physics, rendering, and some APIs are simplified.
- It **cannot load real Roblox assets** (meshes, images, sounds) from the catalog.
- HUD pictures are **2D mockups** of the simulated layout, not phone screenshots from a device.
- Squad “AI” players are **plain scripted bots**, not a language model.
- It is **not a replacement for a Studio playtest** on PC, phone, and console.
- Open Cloud (`--cloud`) is optional, staging-only, and reads the key only from an environment variable such as `ROBLOX_OPEN_CLOUD_KEY`. Nothing is published.

## Sample

`roblox-qa/sample/SampleGame.rbxlx` is a tiny place for trying the tool:

```bash
./bin/roblox-qa check sample
```

## Tests

```bash
python -m unittest tests.test_qa_cli -v
```

GitHub Actions runs the same smoke check on Linux and Windows.

## License

TODO: the repository owner still needs to choose a license. No license file is included yet.

## Credits & Acknowledgments

All scripts in `roblox-qa/` were written from scratch for this suite. They run these open-source tools under the hood, with thanks to their authors and maintainers:

- **Luau** (luau-lang/luau): the standalone Luau CLI that executes the simulator harness.
- **Lune**: a standalone Luau runtime used by game projects' own QA labs (for example Crate Crew's `qa-lab/` runners), credited as part of the Luau tooling ecosystem around this suite.
- **Rojo**: builds a place from `src/` when no `.rbxlx` is given, and provides the sourcemap used for typechecking.
- **Selene**: static linting in the typecheck stage.
- **luau-lsp**: static type analysis in the typecheck stage.
- **Pillow**: renders the 2D HUD PNGs, replay frames and the HUD visual regression diffs.

Ecosystem patterns that inspired parts of the suite:

- **Jest Roblox**: inspired the Jest-compatible `*.spec.luau` runner (`describe` / `it` / `expect`).
- **Roblox Open Cloud Luau Execution API**: inspired the `--cloud` real-Roblox-server runner, which only targets a separate staging place and never publishes.
- **Roblox Studio MCP**: inspired the Studio MCP playtest kit in `roblox-qa/studio-mcp/` for real in-engine playtests and screenshots on a Windows PC.

The Playground page (`index.html`) is the original browser Luau playground from this repository.
