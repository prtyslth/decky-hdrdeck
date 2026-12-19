# UI harness

Lets you run and test the plugin's real UI and backend without a Steam Deck.

```bash
pnpm ui:serve   # then open http://127.0.0.1:8765
pnpm ui:test    # scripted run in headless Chromium (needs Playwright installed)
```

How it fits together:

- `stubs/decky-ui.tsx` and `stubs/decky-api.ts` replace `@decky/ui` and `@decky/api` at bundle time (esbuild `--alias`). The components are plain HTML, so the look is not Steam's, but the code in `src/` runs unchanged.
- `entry.tsx` mounts the plugin in a panel that can be closed and reopened like the Quick Access Menu, and provides a fake `SteamClient` whose launch options are shown next to it.
- `server.py` starts the real `main.Plugin` with a temporary fake home: a Steam library with a handful of games (named mod, generic Unreal mod, HelixSR Scaler already installed, 32-bit DX9, Vulkan-only, native Linux) built from the helpers in `tests/`. Downloads come from canned data. `--delay 2` makes them slow enough to watch the progress bar.
- `smoke.mjs` clicks through install, launch options, HDR toggle, closing the menu mid-install, manual addon files and uninstall, and fails on any browser error.

Nothing in here is shipped in the plugin zip.
