# Roblox Studio MCP playtest kit (Phase 4)

This kit lets an assistant run a **real** Roblox Studio playtest on Kendell's Windows PC: real engine,
real renderer, real screenshots. It complements the Linux simulator in the rest of roblox-qa, which is fast
but cannot render.

Nothing here publishes. Publishing is only allowed when Kendell himself asks for it.

## Files

- studio_playtest_kit.lua — drop-in verification script. Run it during a live Studio Play session
  (via the MCP execute_luau tool, or the Studio command bar). It returns JSON with:
  - script errors captured from ScriptContext.Error since the kit was first installed (server or client)
  - real HUD rects (AbsolutePosition / AbsoluteSize) for every visible GuiObject in PlayerGui
  - overlaps between visible buttons/text boxes, off-screen cutoffs, touch targets under 44 px
  - GuiService.SelectedObject (controller focus), FPS (client, 1 s sample), memory
  - checkpoints recorded with _G.QAKit.checkpoint("name")

## Connect Roblox Studio's built-in MCP server (Windows PC)

1. Update Roblox Studio to the latest version. The built-in MCP server ships with Studio; the
   **Headless Studio MCP** early-access program (announced on the DevForum in December 2026) lets an agent
   drive Studio without clicking through the UI. If the headless option is not visible, use the regular
   built-in MCP server from Studio settings.
2. In Studio open **File > Studio Settings** (Alt+S) and find the MCP / Assistant section. Turn on
   **"Enable Studio as MCP server"**. Studio shows the connection details there.
3. On the same PC, add the Studio MCP server to the MCP client the assistant uses, following the
   connection details Studio shows (usually a local stdio command or a localhost URL). Restart the client.
4. Open the game place in Studio (a local .rbxlx copy is fine; do not publish from this flow).
5. Ask the assistant to use the Studio MCP tools. Typical tool names (they can differ by Studio version):
   - open / load a place, start and stop a playtest (Play / Run)
   - execute_luau — run Luau in the edit session or the running play session (server or client side)
   - read console output
   - capture a screenshot of the viewport
   - send keyboard / mouse / controller input (when available)

## Playtest recipe

1. Start Play (F5) through MCP.
2. execute_luau on the **client**: the contents of studio_playtest_kit.lua. Save the returned JSON as
   studio_kit_lobby.json.
3. For each modal (Shop, Menu, Leaderboard, Field Shop, Admin panel): open it with execute_luau
   (for example fire the same button Activated handlers, or set the panel Visible), then run
   _G.QAKit.checkpoint("Shop open") and take an MCP screenshot.
4. Switch the device emulator (Test tab > Device) to a phone landscape / portrait preset and repeat,
   so the HUD rects reflect 844x390 and 390x844.
5. Stop Play. Compare the kit JSON with the Linux QA report: anything the kit finds that the simulator
   missed is a real in-engine issue.
6. Feed errors into the suite with the telemetry importer if wanted:
   roblox-qa --project <game> --out <dir> --telemetry <telemetry.json>.

## Headless Studio MCP notes

- Early access: features and tool names may change; check the DevForum post
  "Early Access Program: Headless Roblox Studio MCP".
- Headless mode still runs the real engine on the PC, so it needs the PC to be on and Studio installed.
- Keep playtests on local copies. Do not use MCP to publish or to modify live places.
