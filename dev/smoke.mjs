// End-to-end UI check: drives the real plugin UI (with stubbed Decky/Steam,
// see dev/README.md) against the real Python backend in a headless browser.
//
//   node dev/smoke.mjs            (needs Playwright with Chromium)
//
// Exits non-zero on the first failed expectation or on any browser error.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const here = path.dirname(fileURLToPath(import.meta.url));
const shots = process.env.HDRDECK_SHOTS || path.join(here, "out");
mkdirSync(shots, { recursive: true });
const port = 8765 + Math.floor(Math.random() * 1000);
const base = `http://127.0.0.1:${port}`;

const server = spawn("python3", [path.join(here, "server.py"), "--port", String(port), "--delay", "1.2"], {
  stdio: ["ignore", "pipe", "inherit"],
});
await new Promise((resolve, reject) => {
  server.stdout.once("data", resolve);
  server.once("exit", (code) => reject(new Error(`server exited with ${code}`)));
});

const ELDEN = 1245620;
const LIES = 1627720;
let step = "start";
const check = (condition, message) => {
  if (!condition) throw new Error(`[${step}] ${message}`);
  console.log(`  ok  ${message}`);
};

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 820, height: 1500 } });
const problems = [];
page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));

const qam = page.locator("#qam");
const section = (title) => qam.locator(`section[data-section="${title}"]`);
const gameSelect = qam.locator('[data-dropdown$="games"] select, [data-dropdown$="game"] select');
const button = (name) => qam.getByRole("button", { name, exact: true });
// Toggles are controlled components: some only flip after the backend answered.
const setToggle = async (label, on) => {
  const input = qam.locator(".toggle", { hasText: label }).locator("input");
  if ((await input.isChecked()) !== on) await input.click();
  await page.waitForFunction(([el, want]) => el.checked === want, [await input.elementHandle(), on]);
};
const launchOptions = () => page.evaluate(() => window.__launchOptions);
const toasts = () => page.evaluate(() => window.__toasts ?? []);
const waitToast = async (text) => {
  await page.waitForFunction((t) => (window.__toasts ?? []).some((b) => b.includes(t)), text, { timeout: 15000 });
};
const selectGame = async (name) => {
  const value = await gameSelect.locator("option", { hasText: name }).first().getAttribute("value");
  await gameSelect.selectOption(value);
};
const confirmModal = async (title, okText) => {
  const modal = page.locator(".modal", { hasText: title });
  await modal.waitFor();
  await modal.getByRole("button", { name: okText, exact: true }).click();
};
const state = async () => (await fetch(`${base}/state`)).json();
const shot = (name) => page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: true });

try {
  step = "open";
  await page.goto(base);
  await gameSelect.waitFor();
  const labels = await gameSelect.locator("option").allTextContents();
  check(labels.length === 7, `game list has placeholder + 6 Windows games (${labels.join(" | ")})`);
  check(labels.every((l) => !/[★☆●◐✅🚧⚠]/u.test(l)), "game names are plain, no symbols");
  const groupOf = (name) => page.evaluate((n) => [...document.querySelectorAll("#qam optgroup")].find((g) => [...g.children].some((o) => o.textContent === n))?.label, name);
  check((await groupOf("ELDEN RING")) === "RenoDX mod available" && (await groupOf("DOOM Eternal")) === "Other games", "games are grouped by mod availability");
  check(!labels.some((l) => /Hades|Proton/.test(l)), "native Linux games and Proton are hidden");
  await section("Settings").getByText("mods").first().waitFor();
  check((await section("Settings").innerText()).includes("Latest version: 6.6.2"), "latest ReShade version is shown");
  await shot("1-open");

  step = "details";
  await selectGame("ELDEN RING");
  await button("Install ReShade and RenoDX").waitFor();
  let text = await section("ELDEN RING").innerText();
  check(text.includes("RenoDX mod") && text.includes("ELDEN RING") && !/[✅🚧⚠★]/u.test(text), "matched mod is shown, without symbols");
  check(text.includes("DX12, 64-bit") && text.includes("Will be installed as dxgi.dll"), "detected API, bitness and DLL name are shown");
  check(text.includes("Anti-cheat detected"), "anti-cheat warning is shown");

  step = "install";
  await button("Install ReShade and RenoDX").click();
  await confirmModal("Existing DLL found", "Continue");
  await confirmModal("Anti-cheat detected", "Install anyway");
  await qam.locator(".progress").waitFor();
  check(await button("Install ReShade only").isDisabled(), "buttons are locked while installing");
  await shot("2-installing");
  await waitToast("ELDEN RING: ReShade 6.6.2 as dxgi.dll + renodx-");
  await button("Uninstall").waitFor();
  check((await launchOptions())[ELDEN] === 'WINEDLLOVERRIDES="dxgi=n,b" %command%', "launch options were set");
  text = await section("ELDEN RING").innerText();
  check(text.includes("6.6.2") && text.includes("Installed as dxgi.dll") && !text.includes("Launch options missing"), "installed state is shown");
  await page.waitForFunction(() => [...document.querySelectorAll("#qam optgroup")].some((g) => g.label === "Installed" && [...g.children].some((o) => o.textContent === "ELDEN RING")));
  check(true, "game list puts the game under Installed");
  const gameDir = path.join((await state()).home, ".local/share/Steam/steamapps/common/ELDEN RING/Game");
  check(existsSync(path.join(gameDir, "ReShade.ini")), "files are in the game folder");
  await shot("3-installed");

  step = "hdr";
  await setToggle("Enable HDR output", true);
  await button("Fix launch options").waitFor();
  check((await section("ELDEN RING").innerText()).includes("DXVK_HDR=1"), "missing HDR variable is pointed out");
  await button("Fix launch options").click();
  await waitToast("Launch options: DXVK_HDR=1");
  check((await launchOptions())[ELDEN] === 'DXVK_HDR=1 WINEDLLOVERRIDES="dxgi=n,b" %command%', "HDR variable was added");
  await setToggle("Enable HDR output", false);
  await button("Fix launch options").click();
  await page.waitForFunction((id) => window.__launchOptions[id] === 'WINEDLLOVERRIDES="dxgi=n,b" %command%', ELDEN);
  check(true, "HDR variable is removed again when the setting is turned off");

  step = "advanced";
  await setToggle("Advanced options", true);
  const modSelect = qam.locator('[data-dropdown="RenoDX mod"] select');
  await modSelect.locator("option", { hasText: "Cyberpunk 2077" }).waitFor({ state: "attached" });
  check((await modSelect.locator("option").count()) > 20, "mod list is offered for manual choice");
  await modSelect.selectOption({ label: "None (ReShade only)" });
  await section("ELDEN RING").getByText("None found").waitFor();
  check(true, "manual mod choice is applied");
  await modSelect.selectOption({ label: "Automatic" });
  await section("ELDEN RING").getByText("Matched by exact name").waitFor();
  await page.evaluate((file) => (window.__pickFile = file), path.join((await state()).home, "Downloads/renodx-custom.addon64"));
  await button("Install addon from file").click();
  await waitToast("renodx-custom.addon64");
  check(existsSync(path.join(gameDir, "renodx-custom.addon64")), "addon from a file was installed");
  await setToggle("Advanced options", false);

  step = "reopen while busy";
  await selectGame("Lies of P");
  await button("Install ReShade and RenoDX").click();
  await qam.locator(".progress").waitFor();
  await page.locator("#toggle-qam").click(); // close the menu mid-install
  await qam.waitFor({ state: "detached" });
  await page.locator("#toggle-qam").click(); // and open it again
  await button("Install ReShade and RenoDX").waitFor();
  check(await button("Install ReShade and RenoDX").isDisabled(), "reopened menu knows an install is still running");
  await qam.locator(".progress").waitFor();
  await shot("4-reopened");
  await waitToast("Lies of P: ReShade 6.6.2 as dxgi.dll + renodx-ue-extended.addon64");
  await button("Uninstall").waitFor();
  check((await launchOptions())[LIES] === 'WINEDLLOVERRIDES="dxgi=n,b" %command%', "launch options were set although the menu was closed");
  check(!(await button("Uninstall").isDisabled()), "buttons unlock when the install is done");

  step = "helixsr";
  const CP = 1091500;
  await selectGame("Cyberpunk 2077");
  await section("Cyberpunk 2077").getByText("loaded by HelixSR Scaler", { exact: false }).first().waitFor();
  text = await section("Cyberpunk 2077").innerText();
  check(text.includes("Will be installed as ReShade64.dll, loaded by HelixSR Scaler"), "HelixSR Scaler is detected and will load ReShade");
  check(text.includes("Insert opens its menu, Home opens ReShade"), "hotkeys of both menus are explained");
  await button("Install ReShade and RenoDX").click(); // no "existing DLL" dialog: HelixSR's dxgi.dll stays
  await waitToast("Cyberpunk 2077: ReShade 6.6.2 as ReShade64.dll + renodx-");
  await button("Uninstall").waitFor();
  const cpDir = path.join((await state()).home, ".local/share/Steam/steamapps/common/Cyberpunk 2077/bin/x64");
  check(readFileSync(path.join(cpDir, "dxgi.dll")).includes("HelixSR Scaler"), "HelixSR's dxgi.dll is untouched");
  check(readFileSync(path.join(cpDir, "OptiScaler.ini"), "utf8").includes("LoadReshade=true"), "OptiScaler.ini loads ReShade");
  check(((await launchOptions())[CP] ?? "") === "", "no launch option is needed for HelixSR as dxgi.dll");
  check(!(await section("Cyberpunk 2077").innerText()).includes("Launch options missing"), "launch options count as fine");
  await shot("6-helixsr");
  await button("Uninstall").click();
  await confirmModal("Uninstall", "Uninstall");
  await waitToast("Removed ReShade64.dll");
  check(readFileSync(path.join(cpDir, "OptiScaler.ini"), "utf8").includes("LoadReshade=auto"), "uninstall puts OptiScaler.ini back");
  check(existsSync(path.join(cpDir, "dxgi.dll")) && existsSync(path.join(cpDir, "HelixSR/helixsr.dll")), "HelixSR is still installed");

  step = "unsupported";
  await selectGame("DOOM Eternal");
  await section("DOOM Eternal").getByText("Vulkan only").waitFor();
  check(await button("Install ReShade only").isDisabled(), "Vulkan-only game cannot be installed to");
  await selectGame("Baldur's Gate 3");
  await section("Baldur's Gate 3").getByText("DX11 + Vulkan").waitFor();
  check(!(await button("Install ReShade only").isDisabled()), "game with a DirectX and a Vulkan exe is supported");

  step = "uninstall";
  await selectGame("ELDEN RING");
  await button("Uninstall").click();
  await confirmModal("Uninstall", "Uninstall");
  await waitToast("restored dxgi.dll");
  await button("Install ReShade and RenoDX").waitFor();
  check(((await launchOptions())[ELDEN] ?? "") === "", "launch options were cleaned up");
  check(readFileSync(path.join(gameDir, "dxgi.dll")).includes("some other mod"), "the original dxgi.dll is back");
  check(!existsSync(path.join(gameDir, "ReShade.ini")), "plugin files are gone");
  await shot("5-uninstalled");

  step = "update all";
  await button("Update all installed games").click();
  await waitToast("Updated 1 game");
  check(true, "update all works");

  step = "errors";
  check(problems.length === 0, `no browser errors (${problems.join("; ") || "none"})`);
  console.log(`\nUI smoke test passed. Toasts seen:\n - ${(await toasts()).join("\n - ")}`);
} catch (error) {
  await shot("failure").catch(() => undefined);
  console.error(`\nFAILED ${error.message}\nBrowser problems: ${problems.join("; ") || "none"}`);
  process.exitCode = 1;
} finally {
  await browser.close();
  server.kill();
}
