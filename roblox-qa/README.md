# roblox-qa

Portable Roblox game checker. See the repository root `README.md` for install, GUI, and CLI instructions.

Quick start:

```bash
# from the repo root, after setup
./bin/roblox-qa check sample
./start-gui.sh
```

Windows: `setup.bat`, then `start-gui.bat` or `roblox-qa.bat check sample`.

This tool never publishes and never needs an AI service.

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
- **Roblox Studio MCP**: inspired the Studio MCP playtest kit in `studio-mcp/` for real in-engine playtests and screenshots on a Windows PC.
