// End-to-end UI check: drives the real plugin UI (with stubbed Decky/Steam,
// see dev/README.md) against the real Python backend in a headless browser.
//
//   node dev/smoke.mjs            (needs Playwright with Chromium)
//
// Exits non-zero on the first failed expectation or on any browser error.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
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
const page = await browser.newPage({ viewport: { width: 1600, height: 1500 }, permissions: ["clipboard-read", "clipboard-write"] });
const problems = [];
page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));

const qam = page.locator("#qam");
// The panel shows one game, under its header (no section title): its "section" is the panel.
const section = (title) => (["Game", "HDRDeck"].includes(title) ? qam.locator(`section[data-section="${title}"]`) : qam);
// The panel's game choice: a button that opens the list of games in a dialog.
const gamePicker = qam.getByRole("button", { name: /^(Select a game|Change game)$/ });
const pickerModal = page.locator(".modal", { hasText: "Select a game" });
const pickerRows = () => pickerModal.locator(".field").evaluateAll((rows) => rows.map((r) => ({
  name: r.querySelector("label").textContent,
  group: r.closest(".dialog-section")?.dataset.section?.replace(/ \(\d+\)$/, ""),
  icon: !!r.querySelector(".icon img"),
})));
const openPicker = async () => {
  // A press right after a pick is ignored (the A-bounce guard), so try again a moment later.
  for (let i = 0; i < 5 && !(await pickerModal.count()); i++) {
    await gamePicker.click();
    if (!(await pickerModal.count())) await page.waitForTimeout(200);
  }
  await pickerModal.waitFor();
};
const button = (name) => qam.getByRole("button", { name, exact: true });
// The full-screen page (a Decky route), with its categories in a sidebar.
const fullPage = page.locator("#page");
const pageSection = (title) => fullPage.locator(`section[data-section="${title}"]`);
const pageButton = (name) => fullPage.getByRole("button", { name, exact: true });
const showQam = async () => {
  if (!(await qam.count())) await page.locator("#toggle-qam").click();
  await qam.waitFor();
};
const openFullPage = async (tab, via = "gear") => {
  if (!(await fullPage.count())) {
    await showQam();
    if (via === "gear") await qam.locator(".titlebar button").click();
    else await button(via).click();
    await fullPage.waitFor();
  }
  await fullPage.locator(`nav [data-tab="${tab}"]`).click();
  await fullPage.locator(`[data-page="${tab}"]`).waitFor();
  // The highlighted category follows the page (Steam's sidebar picks it by route).
  if ((await fullPage.locator(`nav [data-tab="${tab}"]`).getAttribute("aria-pressed")) !== "true") throw new Error(`the sidebar does not highlight ${tab}`);
};
// Toggles are controlled components: some only flip after the backend answered.
const setToggle = async (label, on, root = qam) => {
  const input = root.locator(".toggle", { hasText: label }).locator("input");
  if ((await input.isChecked()) !== on) await input.click();
  await page.waitForFunction(([el, want]) => el.checked === want, [await input.elementHandle(), on]);
};
const launchOptions = () => page.evaluate(() => window.__launchOptions);
const toasts = () => page.evaluate(() => window.__toasts ?? []);
const findDir = (root, name) => {
  for (const e of readdirSync(root, { withFileTypes: true, recursive: true })) {
    if (e.isDirectory() && e.name === name && (e.parentPath ?? e.path).endsWith("common")) return path.join(e.parentPath ?? e.path, name);
  }
  throw new Error(`no folder ${name}`);
};
// The next toast with this text: earlier ones do not count, several games report the same.
let toastsSeen = 0;
const waitToast = async (text) => {
  const at = await page.waitForFunction(
    ([t, from]) => {
      const i = (window.__toasts ?? []).findIndex((b, n) => n >= from && b.includes(t));
      return i >= 0 ? i + 1 : 0;
    },
    [text, toastsSeen],
    { timeout: 15000 },
  );
  toastsSeen = await at.jsonValue();
};
// The line below a button, where a quick action says how it went. The button keeps its label.
const below = (name, root = qam) => root.locator(".item", { has: page.getByRole("button", { name, exact: true }) }).locator(".description");
const waitBelow = async (name, text, root = qam) => {
  await below(name, root).getByText(text).waitFor();
  check((await root.getByRole("button", { name, exact: true }).count()) === 1, `"${name}" keeps its label and says "${text}" below`);
};
// By name: option values are list positions, which change when the list is re-sorted after an action.
const selectGame = async (name) => {
  await openPicker();
  await pickerModal.locator(".field").filter({ has: page.getByText(name, { exact: true }) }).first().click();
  await pickerModal.waitFor({ state: "detached" });
};
const confirmModal = async (title, okText) => {
  const modal = page.locator(".modal", { hasText: title });
  await modal.waitFor();
  await modal.getByRole("button", { name: okText, exact: true }).click();
};
// Collapsible sections: a focusable Field with the section's label.
const expander = (label) => qam.locator(`[data-field="${label}"][role="button"]`);
const setOpen = async (label, open) => {
  const visible = { "Advanced options": '[data-dropdown="HDR mod"]', Details: '[data-field="Game folder"]' }[label];
  const isOpen = (await qam.locator(visible).count()) > 0;
  if (isOpen !== open) await expander(label).click();
  await qam.locator(visible).first().waitFor({ state: open ? "visible" : "detached" });
};
// The panel opens rarer buttons under Advanced options.
const advanced = async (name) => {
  await setOpen("Advanced options", true);
  return button(name);
};
// Details are only on the full page: opens the game there and returns the page's text.
const detailsOnPage = async (name) => {
  await openFullPage("games");
  await fullPage.locator('[data-page="games"] .field').filter({ has: page.getByText(name, { exact: true }) }).first().click();
  await fullPage.locator('[data-field="Details"][role="button"]').click();
  await fullPage.locator('[data-field="Game folder"]').waitFor();
  const text = await fullPage.innerText();
  await fullPage.getByRole("button", { name: "Back to all games", exact: true }).click();
  await page.locator("#close-page").click();
  await showQam();
  return text;
};
const state = async () => (await fetch(`${base}/state`)).json();
// Waits for something outside the page (a file the backend writes).
const eventually = async (fn, message) => {
  for (let i = 0; i < 50 && !(await fn()); i++) await page.waitForTimeout(100);
  check(await fn(), message);
};
const shot = (name) => page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: true });

try {
  step = "open";
  await page.goto(base);
  await gamePicker.waitFor();
  await page.locator("#toggle-qam").click();
  await qam.waitFor({ state: "detached" });
  await showQam();
  await gamePicker.waitFor();
  await page.waitForTimeout(500);
  check(!(await page.locator(".modal").count()), "no dialog opens by itself, not even the first time");
  check((await gamePicker.innerText()) === "Select a game", "the game button asks for a game");
  await openPicker();
  const rows = await pickerRows();
  const labels = rows.map((r) => r.name);
  check(labels.length === 10 && labels.includes("Starfield"), `game list has the 8 Windows games, a Linux one and the non-Steam one (${labels.join(" | ")})`);
  check(labels.every((l) => !/[★☆●◐✅🚧⚠]/u.test(l)), "game names are plain, no symbols");
  const groupOf = (name) => rows.find((r) => r.name === name)?.group;
  check((await groupOf("ELDEN RING")) === "HDR mod available" && (await groupOf("DOOM Eternal")) === "Other games", "games are grouped by mod availability");
  check((await groupOf("Mafia III: Definitive Edition")) === "HDR mod available", "a game with a Luma mod counts as having one");
  check((await groupOf("Cyberpunk 2077")) === "Other mods installed", "games with other mods get their own group");
  check(!labels.some((l) => /Proton/.test(l)), "Proton is not listed as a game");
  check((await groupOf("Hades")) === "Needs Proton", "a Linux game with a mod made for its Windows version has its own group");
  check(rows.filter((r) => r.icon).length >= 7, "the game list shows each game's Steam icon");
  await page.keyboard.press("Escape");
  await pickerModal.waitFor({ state: "detached" });
  check(!(await qam.locator(".toggle", { hasText: "Set Steam launch options" }).count()), "settings are not in the panel");
  check(!(await qam.getByText("Refresh mod list and rescan games").count()), "neither are updates: the panel is about the game");
  await section("HDRDeck").getByText("HDRDeck update available").waitFor();
  check((await section("HDRDeck").innerText()).includes("Version 0.4.0-build.7 is out (you have 0.4.0-build.5)"), "a newer HDRDeck release is announced");
  await button("Update HDRDeck").click();
  await waitBelow("Update HDRDeck", "Confirm in Decky's window");
  check(
    JSON.stringify(await page.evaluate(() => window.__deckyCalls)) ===
      JSON.stringify([["utilities/install_plugin", "https://github.com/prtyslth/decky-hdrdeck/releases/download/v0.4.0-build.7/decky-hdrdeck.zip", "HDRDeck", "0.4.0-build.7", "ab".repeat(32), 2]]),
    "Update HDRDeck hands that release's zip and its hash to Decky's installer",
  );
  await button("Update HDRDeck").waitFor();
  check(true, "and the button is ready again, whatever was picked in Decky's window");
  // Decky loads the new version but keeps the old panel on screen until the user leaves it.
  await page.evaluate(() => window.__plugin.onDismount());
  await section("HDRDeck").getByText("HDRDeck update available").waitFor({ state: "detached" });
  check(!(await button("Update HDRDeck").count()), "once the new version is in, the old panel no longer offers the update");
  await page.reload();
  await button("Update HDRDeck").waitFor();
  await page.evaluate(() => (window.__deckyRefuses = true));
  await button("Update HDRDeck").click();
  await button("Copy install URL").waitFor();
  check((await section("HDRDeck").innerText()).includes("Install Plugin from URL"), "if Decky does not take it, the install URL is offered instead");
  await button("Copy install URL").first().click();
  await waitBelow("Copy install URL", "Copied");
  check(!(await toasts()).some((t) => t.includes("copied")), "copying is not announced in a toast");
  check(
    (await page.evaluate(() => navigator.clipboard.readText())) === "https://github.com/prtyslth/decky-hdrdeck/releases/latest/download/decky-hdrdeck.zip",
    "the install URL is copied to the clipboard",
  );
  await shot("1-open");
  // B in the game list closes only the dialog.
  await openPicker();
  check(await pickerModal.evaluate((e) => e.contains(document.activeElement)), "the game list takes the focus when it opens");
  check((await pickerModal.locator(".toggle", { hasText: "Only games with an HDR mod" }).count()) === 1, "the HDR-mod filter is in the game list, not in the panel");
  check(!(await qam.locator(".toggle", { hasText: "Only games with an HDR mod" }).count()), "so the panel has one row less");
  await page.keyboard.press("Escape");
  await pickerModal.waitFor({ state: "detached" });
  check((await qam.count()) === 1, "B in the game list closes only the list, not HDRDeck");
  await gamePicker.focus();
  await page.keyboard.press("Escape");
  await qam.waitFor({ state: "detached" });
  check(true, "B on the game button still leaves HDRDeck");
  await showQam();

  step = "details";
  // Picking with A must not open the list again: a press right after a pick opens nothing.
  await selectGame("ELDEN RING");
  await gamePicker.click();
  check((await pickerModal.count()) === 0, "the game list does not open again right after a pick");
  check((await gamePicker.innerText()) === "Change game" && (await qam.locator('[data-field="ELDEN RING"] .icon img').count()) === 1, "the panel shows the picked game with its icon as a header");
  await page.waitForTimeout(700);
  await gamePicker.click();
  await pickerModal.waitFor();
  check(true, "and opens normally a moment later");
  await page.keyboard.press("Escape");
  await pickerModal.waitFor({ state: "detached" });
  await button("Install ReShade and RenoDX").waitFor();
  let text = await section("ELDEN RING").innerText();
  check(text.includes("RenoDX mod") && text.includes("ELDEN RING") && !/[✅🚧⚠★]/u.test(text), "matched mod is shown, without symbols");
  check(!text.includes(".dll") && !text.includes("DX12, 64-bit") && !text.includes("Found by"), "file names and how the mod was found are not in the panel");
  check(!(await expander("Details").count()), "the panel has no Details: they are on the full page");
  check(!(await button("Install ReShade only").count()), "the panel has one main button: Install ReShade only is under Advanced options");
  check(!(await qam.getByText("All games and settings").count()), "no button for the full page: the gear opens it");
  const eldenDetails = await detailsOnPage("ELDEN RING");
  check(eldenDetails.includes("DX12, 64-bit"), "detected API and bitness are in the full page's Details");
  check(eldenDetails.includes("Will be installed as dxgi.dll") && eldenDetails.includes("Found by the game's name"), "so are the DLL name and how the mod was found");
  check((text.match(/ban risk/gi) ?? []).length === 1, "the panel warns about anti-cheat once");
  const gameBody = text.slice(text.indexOf("Change game"));
  check(gameBody.indexOf("Anti-cheat: Easy Anti-Cheat") >= 0 && gameBody.indexOf("Anti-cheat: Easy Anti-Cheat") < gameBody.indexOf("RenoDX mod"), "the anti-cheat warning is the first thing in the game");

  step = "install";
  await button("Install ReShade and RenoDX").click();
  await confirmModal("Existing files found", "Move to backup");
  await confirmModal("Anti-cheat detected", "Install anyway");
  await qam.locator(".progress").first().waitFor();
  const pressedButton = qam.locator(".item", { has: page.locator(".description .progress") }).locator("button");
  await pressedButton.waitFor();
  check(await pressedButton.isDisabled(), "buttons are locked while installing");
  const panelBox = await qam.boundingBox();
  const barBox = await qam.locator(".progress").first().boundingBox();
  check(barBox.x + barBox.width <= panelBox.x + panelBox.width, "progress bar stays inside the panel");
  check(
    // Counted in one go: the bar comes and goes while the install runs.
    await qam.evaluate((el) => {
      const count = (selector) => el.querySelectorAll(selector).length;
      return count(".field .progress") === count(".progress") - count(".item .description .progress");
    }),
    "progress text is a label above the bar",
  );
  // The pressed button (where the focus is) shows the progress too.
  const pressed = qam.locator(".item", { has: page.locator(".description .progress") });
  await pressed.waitFor();
  check((await pressed.locator("button").innerText()) === "Install ReShade and RenoDX", "the install button keeps its label while it runs");
  const progressLine = await pressed.locator(".description").innerText();
  check(progressLine.trim().length > 0 && !progressLine.startsWith("ELDEN RING"), `and the progress is below it ("${progressLine}")`);
  await shot("2-installing");
  await waitToast("Installed: ReShade 6.6.2 + RenoDX");
  check((await toasts()).includes("Installed: ReShade 6.6.2 + RenoDX"), "a clean install has no \"see note\"");
  await button("Update").waitFor();
  check(((await launchOptions())[ELDEN] ?? "") === "", "no launch options for dxgi.dll: Proton loads it by itself");
  text = await section("ELDEN RING").innerText();
  check((text.match(/6\.6\.2/g) ?? []).length === 1 && !text.includes(".dll") && !text.includes("Launch options missing"), "what is installed is said once, in the header");
  check(!/last action/i.test(await qam.innerText()), "an install that went well leaves no extra row");
  await page.waitForTimeout(700);
  await openPicker();
  const after = await pickerRows();
  check(after.some((r) => r.name === "ELDEN RING" && r.group === "Installed by HDRDeck"), "game list puts the game under Installed");
  check(after.filter((r) => r.icon).length >= 7, "the game list shows each game's Steam icon");
  await page.keyboard.press("Escape");
  await pickerModal.waitFor({ state: "detached" });
  const gameDir = path.join((await state()).home, ".local/share/Steam/steamapps/common/ELDEN RING/Game");
  check(existsSync(path.join(gameDir, "ReShade.ini")), "files are in the game folder");
  const eldenIni = () => readFileSync(path.join(gameDir, "ReShade.ini"), "utf8");
  check(eldenIni().includes("[INPUT]\nGamepadNavigation=1"), "ReShade.ini lets the controller open ReShade");
  await shot("3-installed");

  step = "check last launch";
  await button("Check last launch").click();
  await section("ELDEN RING").getByText("No launch since the install").waitFor();
  check(await button("Check last launch").isEnabled(), "before a launch, the check says to start the game first");
  // A launch where ReShade could not load the RenoDX mod (lines as ReShade writes them).
  const eldenAddon = readdirSync(gameDir).find((f) => f.startsWith("renodx-") && f.endsWith(".addon64"));
  const win = "Z:\\Games\\ELDEN RING\\Game";
  writeFileSync(
    path.join(gameDir, "ReShade.log"),
    [
      `INFO  | Initializing crosire's ReShade version '6.6.2.2093' (64-bit) loaded from '${win}\\dxgi.dll' into '${win}\\eldenring.exe' (0x1) ...`,
      "INFO  | Redirecting D3D12CreateDevice(pAdapter = 0, MinimumFeatureLevel = b000, riid = x, ppDevice = 0) ...",
      `INFO  | Loading add-on from '${win}\\${eldenAddon}' ...`,
      `ERROR | Failed to load add-on from '${win}\\${eldenAddon}' with error code 193!`,
    ]
      .map((l) => `12:00:00:000 [  100] | ${l}`)
      .join("\r\n"),
  );
  await button("Check last launch").click();
  await section("ELDEN RING").getByText("The RenoDX mod failed to load").waitFor();
  check(await button("Check last launch").isEnabled(), "the button keeps its label and stays ready; the findings are the answer");
  text = await section("ELDEN RING").innerText();
  check(text.includes("The RenoDX mod failed to load") && text.includes("other bitness"), "a failed add-on load is explained");
  check(text.includes("ReShade 6.6.2.2093, DirectX 12. Log from just now."), "the last launch is summed up");
  check(!(await toasts()).some((t) => t.includes("problem")), "the result is in the panel, not in a toast");
  await shot("3a-log-check");
  await button("Record a detailed log").click();
  await waitBelow("Record a detailed log", "On. Start the game once, then check again.");
  await page.waitForTimeout(6500);
  check(await below("Record a detailed log").getByText("On. Start the game once").isVisible(), "that stays there until the next check");
  check(((await launchOptions())[ELDEN] ?? "").includes("PROTON_LOG=1"), "the detailed log is turned on in the launch options");
  writeFileSync(
    path.join((await state()).home, `steam-${ELDEN}.log`),
    'Proton: 1750000000 proton-10.0-2\n1.0:0120:0124:trace:loaddll:build_module Loaded L"C:\\\\windows\\\\system32\\\\dxgi.dll" at 6FFF: native\n',
  );
  await button("Check last launch").click();
  await section("ELDEN RING").getByText("Proton used its own file").waitFor();
  check(true, "Proton's log is explained");
  check(!(await section("ELDEN RING").innerText()).includes("On. Start the game once"), "and nothing says any more that the log is on");
  check(!((await launchOptions())[ELDEN] ?? "").includes("PROTON_LOG"), "the detailed log is turned off again");

  step = "did HDR work";
  check(!(await qam.getByText("Did HDR work?").count()), "nothing is asked before the game was played");
  const played = async (id, seconds) => {
    await page.evaluate(([i, t]) => ((window.__lastPlayed ??= {})[i] = t), [id, Date.now() / 1000 + seconds]);
    await page.locator("#toggle-qam").click();
    await qam.waitFor({ state: "detached" });
    await showQam();
  };
  await played(ELDEN, 60);
  await qam.getByText("Did HDR work?").waitFor();
  check(!(await button("Check last launch").count()), "after the first launch, the panel asks whether HDR worked");
  await shot("3a-did-hdr-work");
  const noButton = await button("No, find out why").elementHandle();
  await noButton.click();
  await section("ELDEN RING").getByText("The game's HDR setting").waitFor();
  check(await noButton.evaluate((el) => el.isConnected && el.textContent === "Check last launch"), "No checks the last launch, on the same button, so the focus stays");
  check((await section("ELDEN RING").innerText()).includes("The game's HDR setting"), "and says what else to try");
  await played(ELDEN, 120);
  await button("Check last launch").waitFor();
  check(!(await qam.getByText("Did HDR work?").count()), "it is asked only once");
  check((await state()).installs[ELDEN].addon.ask_hdr === null, "the answer is remembered");

  step = "full page";
  await openFullPage("settings", "gear");
  check(!(await qam.count()), "the header's gear opens the full-screen page and closes the panel");
  check(!(await fullPage.innerText()).includes("DXVK_HDR"), "there is no HDR toggle: Steam sets DXVK_HDR itself");
  await setToggle("Open ReShade with the controller", false, fullPage);
  await eventually(() => !eldenIni().includes("GamepadNavigation"), "turning the controller setting off takes the entry out of ReShade.ini");
  await setToggle("Open ReShade with the controller", true, fullPage);
  await eventually(() => eldenIni().includes("GamepadNavigation=1"), "turning it on puts it back");
  await openFullPage("help");
  check((await fullPage.innerText()).includes("Hold L1 + R1 and press ☰ to open ReShade"), "help explains the controller shortcut");
  await openFullPage("updates");
  check((await pageSection("HDRDeck").innerText()).includes("Install URL"), "the install URL stays on the Updates page");
  check((await pageSection("ReShade").innerText()).includes("Latest version: 6.6.2"), "latest ReShade version is shown");
  await openFullPage("games");
  const installedGroup = pageSection("Installed by HDRDeck (1)");
  check((await installedGroup.innerText()).includes("ReShade 6.6.2, RenoDX"), "the page lists every game with what is installed");
  check((await installedGroup.locator(".icon img").count()) >= 1, "the page's game list shows Steam icons");
  await installedGroup.getByText("ELDEN RING", { exact: true }).click();
  await pageButton("Open mod page").or(pageButton("Uninstall")).first().waitFor();
  check(true, "a game opens from the list, with the same actions as in the panel");
  await page.waitForFunction(() => document.activeElement?.textContent === "Update");
  check(true, "opening a game puts the focus on its main button, not the sidebar");
  const header = fullPage.locator('[data-field="ELDEN RING"]');
  check((await header.locator(".icon img").count()) === 1 && (await header.innerText()).includes("ReShade 6.6.2, RenoDX"), "the game page shows the game's icon, name and what is installed");
  await shot("3b-page-game");
  // Details opened here are closed again the next time a game opens.
  await fullPage.locator('[data-field="Details"][role="button"]').click();
  await fullPage.locator('[data-field="Game folder"]').waitFor();
  check((await fullPage.innerText()).includes("Installed as dxgi.dll"), "Details say under which file name ReShade is installed");
  // The D-pad only stops at rows that take the focus: every row with text must, or it cannot be scrolled to.
  await fullPage.locator('[data-field="Advanced options"][role="button"]').click();
  await pageButton("Reset game…").waitFor();
  const unreachable = await fullPage
    .locator('[data-page="games"] .field')
    .evaluateAll((rows) => rows.filter((e) => e.tabIndex < 0 && !e.querySelector(".progress, .icon")).map((e) => e.textContent));
  check(unreachable.length === 0, `every text row of a game can be reached with the D-pad (${unreachable.join(" | ")})`);
  const buttonsOf = await fullPage.locator('[data-page="games"] button').allInnerTexts();
  check(buttonsOf.indexOf("Uninstall") < buttonsOf.indexOf("Remove RenoDX mod") && buttonsOf.filter((t) => t === "Reset game…").length === 1, "Uninstall is in view; removing the mod and the reset are under Advanced options");
  await pageButton("Back to all games").click();
  await installedGroup.waitFor();
  check(true, "and goes back to the list");
  await page.waitForFunction((id) => document.activeElement?.classList.contains(`hdrdeck-game-${id}`), ELDEN);
  check(true, "back in the list, the focus is on the game's row, not the sidebar");
  await installedGroup.getByText("ELDEN RING", { exact: true }).click();
  await pageButton("Back to all games").waitFor();
  check((await fullPage.locator('[data-field="Game folder"]').count()) === 0, "Details are closed again when a game opens");
  await pageButton("Back to all games").focus();
  await page.keyboard.press("Escape");
  await installedGroup.waitFor();
  check((await fullPage.count()) === 1, "B goes back to the list too");
  // Steam can still put the focus on the sidebar; B there must go back to the list as well.
  await installedGroup.getByText("ELDEN RING", { exact: true }).click();
  await pageButton("Back to all games").waitFor();
  await fullPage.locator('nav [data-tab="games"]').focus();
  await page.keyboard.press("Escape");
  await installedGroup.waitFor();
  check((await fullPage.count()) === 1, "B in the sidebar with a game open goes back to the list, not out of HDRDeck");
  await openFullPage("settings");
  await fullPage.locator('[data-page="settings"] input, [data-page="settings"] button').first().focus();
  await page.keyboard.press("Escape");
  await fullPage.locator('[data-page="games"]').waitFor();
  check((await fullPage.count()) === 1, "B on another page goes back to the game list, not out of HDRDeck");
  await openFullPage("settings");
  await fullPage.locator('nav [data-tab="settings"]').focus();
  await page.keyboard.press("Escape");
  await fullPage.locator('[data-page="games"]').waitFor();
  check((await fullPage.count()) === 1, "B in the sidebar on another page also goes back to the game list");
  await shot("3c-page-games");
  await fullPage.locator('nav [data-tab="games"]').focus();
  await page.keyboard.press("Escape");
  await fullPage.waitFor({ state: "detached" });
  check(true, "B on the game list leaves the full page");
  // The same with Decky 4's module search, and when Steam's history cannot be found at all.
  await openFullPage("settings");
  await page.evaluate(() => (window.__decky4 = true));
  await fullPage.locator('nav [data-tab="settings"]').focus();
  await page.keyboard.press("Escape");
  await fullPage.locator('[data-page="games"]').waitFor();
  check((await fullPage.count()) === 1, "Decky 4: B on another page goes back to the game list");
  await openFullPage("settings");
  await page.evaluate(() => (window.__decky4 = "none"));
  await fullPage.locator('nav [data-tab="settings"]').focus();
  await page.keyboard.press("Escape");
  await fullPage.waitFor({ state: "detached" });
  check(true, "without Steam's history, B leaves the page instead of getting stuck");
  await page.evaluate(() => delete window.__decky4);
  await showQam();

  step = "advanced";
  await setOpen("Advanced options", true);
  // Steam re-creates the panel when a dropdown menu opens; simulate that by closing and reopening it.
  await page.locator("#toggle-qam").click();
  await qam.waitFor({ state: "detached" });
  await page.locator("#toggle-qam").click();
  await qam.locator('[data-dropdown="HDR mod"]').waitFor();
  check(true, "advanced options stay open when the panel is re-created");
  const modSelect = qam.locator('[data-dropdown="HDR mod"] select');
  await modSelect.locator("option", { hasText: "Cyberpunk 2077" }).waitFor({ state: "attached" });
  check((await modSelect.locator("option").count()) > 20, "mod list is offered for manual choice");
  const modGroups = await modSelect.locator("optgroup").evaluateAll((gs) => gs.map((g) => g.label.replace(/ \(\d+\)$/, "")));
  check(modGroups.join() === "RenoDX mods,Luma mods", "the mod list is split into RenoDX and Luma groups");
  check((await modSelect.locator('optgroup[label^="Luma"] option', { hasText: "Mafia III" }).count()) === 1, "Luma mods are listed without a prefix in their group");
  await modSelect.selectOption({ label: "None (ReShade only)" });
  await section("ELDEN RING").getByText("None found").waitFor();
  check(true, "manual mod choice is applied");
  await modSelect.selectOption({ label: "Automatic" });
  await section("ELDEN RING").getByText("None found").waitFor({ state: "detached" });
  await page.evaluate((file) => (window.__pickFile = file), path.join((await state()).home, "Downloads/renodx-custom.addon64"));
  await button("Install addon from file").click();
  await waitToast("Installed: ReShade 6.6.2");
  check(existsSync(path.join(gameDir, "renodx-custom.addon64")), "addon from a file was installed");
  await setOpen("Advanced options", false);

  step = "reopen while busy";
  await selectGame("Lies of P");
  await button("Install ReShade and RenoDX").click();
  await qam.locator(".progress").first().waitFor();
  await page.locator("#toggle-qam").click(); // close the menu mid-install
  await qam.waitFor({ state: "detached" });
  await page.locator("#toggle-qam").click(); // and open it again
  const stillRunning = qam.locator(".item", { has: page.locator(".description .progress") }).locator("button");
  await stillRunning.waitFor();
  check(await stillRunning.isDisabled(), "reopened menu knows an install is still running, and its button still shows the progress");
  await qam.locator(".progress").first().waitFor();
  await shot("4-reopened");
  await waitToast("Installed: ReShade 6.6.2 + RenoDX");
  const lies = (await state()).installs[LIES];
  check(lies.reshade.file === "dxgi.dll" && lies.addon.file === "renodx-ue-extended.addon64", "the right files were installed");
  await button("Update").waitFor();
  check(!(await section("Lies of P").innerText()).includes("Launch options missing"), "install finished although the menu was closed");
  check(!(await button("Update").isDisabled()), "buttons unlock when the install is done");
  text = await section("Lies of P").innerText();
  check(text.includes("Turn HDR off in the game's display settings"), "the in-game HDR setting the mod needs is shown");
  const hdrSelect = qam.locator('[data-dropdown="In-game HDR"] select');
  check((await hdrSelect.locator("option:checked").textContent()) === "Automatic (Off)", "Automatic HDR setting says what it means");
  await hdrSelect.selectOption({ label: "On: RenoDX improves the game's HDR" });
  await section("Lies of P").getByText("Turn HDR on in the game's display settings").waitFor();
  const liesIni = readFileSync(path.join((await state()).installs[LIES].target_dir, "ReShade.ini"), "utf8");
  check(/Set_Path\s*=\s*0/.test(liesIni), "choosing On writes the mod's setting right away");
  await hdrSelect.selectOption({ label: "Automatic (On)" }).catch(() => hdrSelect.selectOption({ index: 0 }));

  step = "helixsr";
  const CP = 1091500;
  await selectGame("Cyberpunk 2077");
  await section("Cyberpunk 2077").getByText("Other mods in this game").waitFor();
  text = await section("Cyberpunk 2077").innerText();
  check(text.includes("Other mods in this game") && text.includes("HelixSR"), "other mods are listed");
  const cpDetails = await detailsOnPage("Cyberpunk 2077");
  check(cpDetails.includes("Insert opens its menu, L1 + R1 + ☰ (or Home) opens ReShade"), "hotkeys of both menus are explained");
  check(cpDetails.includes("Will be installed as ReShade64.dll, loaded by HelixSR Scaler"), "HelixSR Scaler is detected and will load ReShade");
  check(/OptiScaler\.ini/.test(cpDetails), "Details name the other mods' files");
  check(/found by|listed in/.test(cpDetails), "details say why each mod file was detected");
  await button("Install ReShade and RenoDX").click(); // no "existing DLL" dialog: HelixSR's dxgi.dll stays
  await waitToast("Installed: ReShade 6.6.2 + RenoDX");
  check((await state()).installs[CP].reshade.file === "ReShade64.dll", "ReShade is installed under the name HelixSR loads");
  await button("Update").waitFor();
  const cpDir = path.join((await state()).home, ".local/share/Steam/steamapps/common/Cyberpunk 2077/bin/x64");
  check(readFileSync(path.join(cpDir, "dxgi.dll")).includes("HelixSR Scaler"), "HelixSR's dxgi.dll is untouched");
  check(readFileSync(path.join(cpDir, "OptiScaler.ini"), "utf8").includes("LoadReshade=true"), "OptiScaler.ini loads ReShade");
  check(((await launchOptions())[CP] ?? "") === "", "no launch option is needed for HelixSR as dxgi.dll");
  check(!(await section("Cyberpunk 2077").innerText()).includes("Launch options missing"), "launch options count as fine");
  await shot("6-helixsr");
  await (await advanced("Uninstall")).click();
  await confirmModal("Uninstall", "Uninstall");
  await waitToast("Uninstalled");
  check(readFileSync(path.join(cpDir, "OptiScaler.ini"), "utf8").includes("LoadReshade=auto"), "uninstall puts OptiScaler.ini back");
  check(existsSync(path.join(cpDir, "dxgi.dll")) && existsSync(path.join(cpDir, "HelixSR/helixsr.dll")), "HelixSR is still installed");

  step = "reset game";
  const gameDialog = page.locator(".modal", { hasText: "Reset Cyberpunk 2077" });
  const gameToggle = async (label, on) => {
    const input = gameDialog.locator(".toggle", { hasText: label }).first().locator("input");
    if ((await input.isChecked()) !== on) await input.click();
  };
  const cpOptions = "~/.lsfg %command% -windowed";
  await page.evaluate(([id, opts]) => (window.__launchOptions[id] = opts), [CP, cpOptions]);
  // Cancelling while Steam re-creates the panel behind the dialog leaves nothing locked.
  await (await advanced("Reset game…")).click();
  await gameDialog.waitFor();
  check((await gameDialog.innerText()).includes(`Now: ${cpOptions}`), "the dialog shows the current launch options");
  check((await gameDialog.innerText()).includes("This also turns lsfg-vk off for this game"), "the dialog says which plugin clearing them turns off");
  check(await gameDialog.locator(".toggle", { hasText: "Remove mods" }).locator("input").isChecked(), "removing mods is preselected");
  await page.evaluate(() => document.getElementById("toggle-qam").click());
  await qam.waitFor({ state: "detached" });
  await page.evaluate(() => document.getElementById("toggle-qam").click());
  await gameDialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await gameDialog.waitFor({ state: "detached" });
  await page.waitForTimeout(1000);
  check(!(await button("Reset game…").isDisabled()) && (await qam.locator(".progress").count()) === 0, "cancelling the game reset leaves nothing locked");
  // Only the Proton version.
  await button("Reset game…").click();
  await gameDialog.waitFor();
  await gameToggle("Remove mods", false);
  check(await gameDialog.getByRole("button", { name: "Reset", exact: true }).isDisabled(), "nothing picked, nothing to reset");
  await gameToggle("Reset Proton version", true);
  await gameDialog.getByRole("button", { name: "Reset", exact: true }).click();
  await waitToast("Reset done");
  check((await page.evaluate(() => window.__compatTools ?? {}))[CP] === "", "the compatibility tool was reset");
  check(existsSync(path.join(cpDir, "dxgi.dll")) && (await launchOptions())[CP] === cpOptions, "mods and launch options were left alone");
  // Mods and launch options.
  await button("Reset game…").click();
  await gameDialog.waitFor();
  await gameToggle("Clear launch options", true);
  await gameDialog.getByRole("button", { name: "Reset", exact: true }).click();
  await waitToast("Reset, Steam verifies the files");
  check(((await launchOptions())[CP] ?? "") === "", "the launch options were cleared");
  check(!existsSync(path.join(cpDir, "dxgi.dll")) && !existsSync(path.join(cpDir, "HelixSR")) && !existsSync(path.join(cpDir, "OptiScaler.ini")), "reset removed HelixSR Scaler");
  check((await page.evaluate(() => window.__verified ?? [])).includes(CP), "Steam was asked to verify the game");
  await section("Cyberpunk 2077").getByText("Other mods in this game").waitFor({ state: "detached" });
  await setOpen("Advanced options", true);
  await button("Delete backups").click();
  await confirmModal("Delete backups", "Delete");
  const deleted = below("Delete backups").getByText(/^Deleted \d+ files?$/);
  await deleted.waitFor();
  check(!(await toasts()).some((t) => t.includes("Backups deleted")), "deleting backups answers below the button, not in a toast");
  await deleted.waitFor({ state: "detached", timeout: 10000 });
  check(true, "backups of a game can be deleted");
  await setOpen("Advanced options", false);

  step = "unsupported";
  await selectGame("DOOM Eternal");
  await section("DOOM Eternal").getByText("Vulkan only").waitFor();
  check((await section("DOOM Eternal").innerText()).includes("Not supported for this game"), "the panel says why Install is off");
  check(await button("Install ReShade only").isDisabled(), "Vulkan-only game cannot be installed to");
  await selectGame("Baldur's Gate 3");
  await button("Install ReShade only").waitFor();
  check(!(await button("Install ReShade only").isDisabled()), "game with a DirectX and a Vulkan exe is supported");

  step = "luma";
  const MAFIA = 360430;
  await selectGame("Mafia III: Definitive Edition");
  await button("Install ReShade and Luma").waitFor();
  text = await section("Mafia III: Definitive Edition").innerText();
  check(text.includes("Luma mod") && text.includes("By Pumbo"), "the Luma mod is matched");
  const mafiaBefore = await detailsOnPage("Mafia III: Definitive Edition");
  check(mafiaBefore.includes("Found through RHI's game list"), "through RHI's name mapping");
  check(mafiaBefore.includes("The build that comes with the Luma mod. Will be installed as dxgi.dll"), "Details say Luma brings its own build");
  await button("Install ReShade and Luma").click();
  await waitToast("Installed: ReShade 6.8.0 + Luma");
  await button("Update").waitFor();
  check((await (await advanced("Remove Luma mod")).count()) === 1, "removing the mod is under Advanced options");
  text = await section("Mafia III: Definitive Edition").innerText();
  check(!text.includes("A newer ReShade is available"), "no ReShade update is offered for the mod's own build");
  const mafiaDir = path.join((await state()).home, ".local/share/Steam/steamapps/common/Mafia III");
  check(existsSync(path.join(mafiaDir, "Luma/Mafia III")) && readFileSync(path.join(mafiaDir, "nvngx_dlss.dll"), "utf8") === "Luma's DLSS", "the mod's folder and files are in the game");
  const mafiaDetails = await detailsOnPage("Mafia III: Definitive Edition");
  check(mafiaDetails.includes("Replaced game files") && mafiaDetails.includes("nvngx_dlss.dll"), "Details list the replaced game files");
  check(((await launchOptions())[MAFIA] ?? "") === "", "no launch options for dxgi.dll");
  await shot("9-luma");
  await (await advanced("Uninstall")).click();
  await confirmModal("Uninstall", "Uninstall");
  await waitToast("Uninstalled, earlier files are back");
  check(readFileSync(path.join(mafiaDir, "nvngx_dlss.dll"), "utf8") === "the game's own DLSS", "uninstall puts the game's own file back");
  check(!existsSync(path.join(mafiaDir, "Luma")) && !existsSync(path.join(mafiaDir, "dxgi.dll")), "and removes the mod");
  await page.waitForFunction(() => ![...document.querySelectorAll("#qam optgroup")].some((g) => g.label === "Installed by HDRDeck" && [...g.children].some((o) => o.textContent.startsWith("Mafia III"))));

  step = "other launchers";
  const home = (await state()).home;
  mkdirSync(path.join(home, ".config/mako-render"), { recursive: true });
  writeFileSync(
    path.join(home, ".config/mako-render/profile-wrapper-settings.json"),
    JSON.stringify({ version: 1, profiles: { mako: { disable_hdr_exposure: true } } }),
  );
  await page.evaluate(() => (window.__launchOptions[19680] = "~/fgmod/fgmod %command%"));
  await selectGame("Alice: Madness Returns");
  await section("Alice: Madness Returns").getByText("Decky Framegen and ReShade clash", { exact: true }).waitFor();
  check(true, "Decky Framegen in the launch options is spotted");
  await (await advanced("Install ReShade only")).click();
  await waitToast("Install failed");
  await qam.locator('[data-field="Install failed"]').waitFor();
  check((await qam.locator('[data-field="Install failed"]').innerText()).includes("cannot load ReShade in 32-bit games"), "a failed install says why, below the button");
  await shot("8f-install-failed");
  const aliceDir = path.join(home, ".local/share/Steam/steamapps/common/Alice Madness Returns/Binaries/Win32");
  check(!existsSync(path.join(aliceDir, "d3d9.dll")), "ReShade does not go where Decky Framegen would replace it");
  await page.evaluate(() => (window.__launchOptions[1086940] = "~/fgmod/fgmod %command%"));
  await selectGame("Baldur's Gate 3");
  await section("Baldur's Gate 3").getByText("Start the game once first", { exact: true }).waitFor();
  check(true, "64-bit games are told to start once so Decky Framegen's OptiScaler can load ReShade");
  await page.evaluate(() => (window.__launchOptions[1627720] = "/home/deck/.local/bin/mako-run %command%"));
  await selectGame("Lies of P");
  await section("Lies of P").getByText("MAKO hides HDR", { exact: true }).waitFor();
  check((await section("Lies of P").innerText()).includes("Enable HDR (Restart)"), "MAKO hiding HDR from the game is explained");
  await shot("8-mako");
  await openFullPage("compat");
  const compatGames = pageSection("Games with HDRDeck");
  await compatGames.getByText("Lies of P", { exact: true }).waitFor();
  check((await compatGames.innerText()).includes("MAKO hides HDR"), "Other plugins lists the games where another plugin hides HDR");
  check((await compatGames.innerText()).includes("No problems in the other games"), "and says which games are fine");
  await shot("8b-other-plugins");
  await page.locator("#close-page").click();
  await showQam();
  await page.evaluate(() => {
    delete window.__launchOptions[19680];
    delete window.__launchOptions[1086940];
    delete window.__launchOptions[1627720];
  });

  step = "uninstall";
  await selectGame("ELDEN RING");
  await (await advanced("Uninstall")).click();
  await confirmModal("Uninstall", "Uninstall");
  await waitToast("Uninstalled, earlier files are back");
  await button("Install ReShade and RenoDX").waitFor();
  check(((await launchOptions())[ELDEN] ?? "") === "", "launch options were cleaned up");
  check(readFileSync(path.join(gameDir, "dxgi.dll")).includes("some other mod"), "the original dxgi.dll is back");
  check(!existsSync(path.join(gameDir, "ReShade.ini")), "plugin files are gone");
  await shot("5-uninstalled");

  step = "install on several games";
  await openFullPage("games");
  await fullPage.locator('[data-page="games"]').getByText("Install on several games").waitFor();
  await pageButton("Choose…").click();
  const bulk = page.locator(".modal", { hasText: "Install HDR mods" });
  await bulk.waitFor();
  const bulkSections = await bulk.locator(".dialog-section").evaluateAll((els) => els.map((e) => e.dataset.section));
  check(bulkSections.some((t) => /^Anti-cheat: ban risk/.test(t)), `games with anti-cheat are listed apart (${bulkSections.join(" | ")})`);
  const bulkToggle = (name) => bulk.locator(".toggle", { hasText: name }).first().locator("input");
  check(!(await bulkToggle("ELDEN RING").isChecked()), "a game with anti-cheat is not ticked");
  check(await bulkToggle("Mafia III: Definitive Edition").isChecked(), "a game with its own mod and nothing in the way is ticked");
  check(!(await bulkToggle("Starfield").isChecked()) && (await bulk.locator(".toggle", { hasText: "Starfield" }).innerText()).includes("looked up by name"), "a non-Steam game is not ticked, and says why");
  check(!(await bulk.locator(".toggle", { hasText: "Lies of P" }).count()), "games with HDRDeck already are not listed");
  await bulk.getByRole("button", { name: "Select none", exact: true }).click();
  check((await bulk.innerText()).includes("Tick at least one game."), "the dialog says why Install is off");
  await bulkToggle("ELDEN RING").click();
  check((await bulk.innerText()).includes("Will install in 1 game. 1 of them has anti-cheat."), "the summary repeats the anti-cheat risk");
  await bulk.getByRole("button", { name: "Install in 1 game", exact: true }).click();
  await confirmModal("Anti-cheat: ban risk", "Install anyway");
  check(true, "anti-cheat games need a second, explicit yes");
  await waitToast("Installed in 1 game");
  await fullPage.getByText("Installed: ELDEN RING.").waitFor();
  check(true, "the game list says how the batch install went");
  await pageSection("Installed by HDRDeck (2)").getByText("ELDEN RING", { exact: true }).click();
  await pageButton("Update").waitFor();
  check(!(await fullPage.innerText()).includes("Installed: ELDEN RING."), "a game's own page does not repeat it");
  await pageButton("Back to all games").click();
  check(!!(await state()).installs[ELDEN], "the ticked game is installed");
  await page.locator("#close-page").click();
  await showQam();

  step = "update all";
  await openFullPage("updates");
  await pageButton("Update all").click();
  // Nothing changed since the install, so nothing is downloaded again.
  await waitBelow("Update all", "All up to date", fullPage);
  check(true, "update all skips games that are already current and says so");
  await pageButton("Check").click();
  await waitBelow("Check", "0.4.0-build.7 available", fullPage);

  step = "repair";
  await openFullPage("games");
  const eldenRec = (await state()).installs[ELDEN];
  const eldenDll = path.join(eldenRec.target_dir, eldenRec.reshade.file);
  // Uninstall puts this newer file back, and Reset all then leaves it alone.
  writeFileSync(eldenDll, "some other mod, a file from a game update");
  await openFullPage("updates");
  await fullPage.getByText(`Replaced: ${eldenRec.reshade.file}.`).waitFor();
  check(true, "a file replaced by a game update shows on the Updates page");
  await shot("5-updates-news");
  await pageButton("Repair").click();
  await waitBelow("Repair", "Repaired 1 game", fullPage);
  check(!readFileSync(eldenDll).includes("a file from a game update"), "Repair installs the file again");
  await fullPage.getByText("Needs repair").waitFor({ state: "detached" });
  check(true, "a repaired install leaves the list");

  step = "uninstall several";
  await openFullPage("reset");
  await pageButton("Choose…").click();
  const uninstallDialog = page.locator(".modal", { hasText: "Uninstall from several games" });
  await uninstallDialog.waitFor();
  check((await uninstallDialog.innerText()).includes("Tick at least one game."), "nothing is ticked for a batch uninstall at first");
  await uninstallDialog.locator(".toggle", { hasText: "ELDEN RING" }).first().locator("input").click();
  await uninstallDialog.getByRole("button", { name: "Uninstall from 1 game", exact: true }).click();
  await waitToast("Uninstalled from 1 game");
  check(!(await state()).installs[ELDEN], "the ticked game is uninstalled");

  step = "non-Steam game";
  const SF = 3000000001;
  await page.locator("#close-page").click();
  await showQam();
  await page.evaluate((id) => (window.__launchOptions[id] = "-quick"), SF);
  await selectGame("Starfield");
  await setOpen("Advanced options", true);
  await qam.locator('[data-dropdown="ReShade DLL name"] select').selectOption({ label: "dinput8.dll" });
  // Steam not taking the launch options: a note says so, and goes once the fix worked.
  await page.evaluate(() => (window.__launchRefuses = true));
  await button("Install ReShade and RenoDX").click();
  await waitToast("(see note)");
  await qam.locator('[data-field="Note"]', { hasText: "Could not set the launch options" }).waitFor();
  await button("Fix launch options").click();
  await qam.locator('[data-field="Could not fix them"]').waitFor();
  check(true, "a fix that did not work says so in a row");
  await page.evaluate(() => (window.__launchRefuses = false));
  await button("Fix launch options").click();
  await waitBelow("Fix launch options", "Fixed");
  check(!(await qam.getByText(/Could not (fix|set)/).count()), "and the row is gone once it worked");
  await button("Update").waitFor();
  const sfDir = path.join((await state()).home, "Games/Starfield");
  check(existsSync(path.join(sfDir, "dinput8.dll")), "a non-Steam game gets ReShade next to its .exe");
  check((await launchOptions())[SF] === 'WINEDLLOVERRIDES="dinput8=n,b" %command% -quick', "its launch options are set, and its own kept");
  await (await advanced("Reset game…")).click();
  const sfDialog = page.locator(".modal", { hasText: "Reset Starfield" });
  await sfDialog.waitFor();
  check((await sfDialog.innerText()).includes("Steam cannot verify a non-Steam game"), "the reset says that Steam cannot check its files");
  check(!(await sfDialog.locator(".toggle", { hasText: "Proton" }).count()), "and leaves its Proton version alone");
  await sfDialog.getByRole("button", { name: "Reset", exact: true }).click();
  await waitToast("Reset done");
  await button("Install ReShade and RenoDX").waitFor();
  check(readdirSync(sfDir).join() === "Starfield.exe", "the reset leaves only the game");
  check((await launchOptions())[SF] === "-quick", "and its own launch options");
  check(!(await page.evaluate(() => window.__verified ?? [])).includes(SF), "Steam is not asked to verify it");

  step = "game page";
  await openFullPage("games");
  await fullPage.locator('[data-page="games"] .field').filter({ has: page.getByText("Mafia III: Definitive Edition", { exact: true }) }).first().click();
  await page.waitForFunction(() => document.activeElement?.textContent === "Install ReShade and Luma");
  check(true, "in a game without HDRDeck, Install has the focus");
  const order = await fullPage.locator('[data-page="games"] button').allInnerTexts();
  check(order.indexOf("Install ReShade and Luma") === 1, `and is the first button after Back (${order.slice(0, 4).join(" | ")})`);
  await shot("8d-page-install");
  await pageButton("Back to all games").click();
  // One A press opens the game and could reach the button that gets the focus: nothing may install.
  await page.evaluate(() => {
    const row = [...document.querySelectorAll('[data-page="games"] .field')].find((e) => e.textContent.includes("Mafia III: Definitive Edition"));
    row.click();
    return new Promise((done) => setTimeout(() => {
      document.querySelector(".hdrdeck-primary button")?.click();
      done();
    }, 150));
  });
  await page.waitForTimeout(700);
  check(!(await state()).installs[360430] && !(await page.locator(".modal").count()), "the press that opens a game does not press Install");
  await pageButton("Install ReShade only").click();
  await pageButton("Add Luma mod").or(pageButton("Update")).first().waitFor();
  check((await fullPage.locator(".hdrdeck-primary button").innerText()) !== "Install ReShade only" && (await fullPage.locator(".hdrdeck-primary button").innerText()).startsWith("Add"), "with ReShade but no mod, adding the mod is the main button");
  check((await pageButton("Update").count()) === 1, "and Update is still there");
  await pageButton("Uninstall").click();
  await confirmModal("Remove ReShade", "Uninstall");
  await pageButton("Install ReShade and Luma").waitFor();
  await page.locator("#close-page").click();
  await showQam();

  step = "needs Proton";
  const HADES = 1145360;
  await selectGame("Hades");
  await button("Switch to Proton…").waitFor();
  const waiting = qam.locator('[data-field="Waiting for the Windows version"]');
  check(!(await button("Install ReShade and RenoDX").count()), "a Linux version offers no install");
  await shot("8c-needs-proton");
  await page.waitForTimeout(700); // a press right after a dialog (here: the game list) is ignored
  await page.evaluate(() => (window.__steamRefuses = true));
  await button("Switch to Proton…").click();
  await confirmModal("Switch to the Windows version", "Switch");
  await qam.getByText("Steam did not take the switch").waitFor();
  check((await qam.innerText()).includes("Compatibility"), "if Steam does not take it, the page says how to do it by hand");
  await page.waitForTimeout(700);
  await button("Switch to Proton…").waitFor();
  await page.evaluate(() => (window.__steamRefuses = false));
  const switchModal = page.locator(".modal", { hasText: "Switch to the Windows version" });
  await page.evaluate(() => (window.__noToolList = true));
  await button("Switch to Proton…").click();
  await confirmModal("Switch to the Windows version", "Switch");
  await qam.locator('[data-field="Switching to Proton"]').waitFor();
  check(await button("Switch to Proton…").isEnabled(), "while Steam is asked, the row says so and the button stays as it is");
  // Steam re-creates the panel when a dialog opens: the switch must not get lost with the old one.
  await page.locator("#toggle-qam").click();
  await qam.waitFor({ state: "detached" });
  await showQam();
  await waiting.waitFor();
  check((await page.evaluate((id) => window.__compatTools[id], HADES)) === "proton_10", "a panel re-created during the switch shows the next step");
  check(true, "without a list from Steam, the known versions are tried until it takes one");
  await page.evaluate((id) => {
    window.__noToolList = false;
    window.__compatTools[id] = "";
  }, HADES);
  await selectGame("DOOM Eternal");
  await selectGame("Hades");
  await page.waitForTimeout(700);
  await button("Switch to Proton…").click();
  await switchModal.waitFor();
  check(/Proton 10\.0-3/.test(await switchModal.innerText()) && /Steam Cloud/.test(await switchModal.innerText()), "it names the newest stable Proton and warns about saves");
  await switchModal.getByRole("button", { name: "Cancel", exact: true }).click();
  await switchModal.waitFor({ state: "detached" });
  check(!(await page.evaluate((id) => window.__compatTools?.[id], HADES)), "nothing is switched without a yes");
  await page.waitForTimeout(700); // a press right after a dialog is ignored
  await page.evaluate(() => (window.__protonStable = true));
  await button("Switch to Proton…").click();
  await switchModal.waitFor();
  check((await switchModal.innerText()).includes("Proton Stable"), "Proton Stable is preferred when Steam has it");
  const switchButton = await button("Switch to Proton…").elementHandle();
  await switchModal.getByRole("button", { name: "Switch", exact: true }).click();
  await switchButton.evaluate((b) => b.focus()); // Steam gives the focus back to the pressed button
  await waiting.waitFor();
  check((await page.evaluate((id) => window.__compatTools[id], HADES)) === "proton_10", "it counts as switched when Steam reports the version behind it");
  await button("Open Downloads").waitFor();
  check((await page.evaluate(() => document.activeElement?.textContent)) === "Open Downloads", "the focus stays on the button, which now opens Steam's downloads");
  check((await waiting.innerText()).includes("proton_10"), "the page names the Proton in use");
  await shot("8d-waiting-for-windows");
  await openFullPage("games");
  await fullPage.locator('[data-page="games"] .field').filter({ has: page.getByText("Hades", { exact: true }) }).first().click();
  await pageButton("Open Downloads").waitFor();
  const world = path.dirname((await state()).home);
  const manifest = path.join(findDir(world, "Hades"), "..", "..", "appmanifest_1145360.acf");
  const installedManifest = readFileSync(manifest, "utf8");
  const setFlags = (flags) => writeFileSync(manifest, installedManifest.replace(/("StateFlags"\s+)"\d+"/, `$1"${flags}"`));
  setFlags(1026); // Steam is updating it
  writeFileSync(path.join(findDir(world, "Hades"), "Hades.exe"), readFileSync(path.join(findDir(world, "Mafia III"), "mafia3definitiveedition.exe")));
  await page.waitForResponse((r) => r.request().postData()?.includes("windows_ready"), { timeout: 15000 });
  await page.waitForTimeout(500);
  check(await pageButton("Open Downloads").isVisible(), "a download that is not finished does not count, even with an .exe there");
  // "Open Downloads" leads away from here, so coming back during the download is the normal case.
  await page.locator("#close-page").click();
  await showQam();
  await waiting.waitFor();
  await page.waitForTimeout(1000);
  check((await waiting.count()) === 1 && !(await button("Install ReShade and RenoDX").count()), "the panel still waits when it is opened again during the download");
  await openFullPage("updates");
  await openFullPage("games");
  if (await pageButton("Back to all games").count()) await pageButton("Back to all games").click();
  await fullPage.locator('[data-page="games"] .field').filter({ has: page.getByText("Hades", { exact: true }) }).first().click();
  await pageButton("Open Downloads").waitFor();
  check(true, "and so does the full page");
  setFlags(4);
  await pageButton("Install ReShade and RenoDX").waitFor({ timeout: 15000 });
  await page.waitForFunction(() => document.activeElement?.textContent === "Install ReShade and RenoDX");
  check(true, "once the download is done, the normal game page opens by itself with the focus on Install");
  await page.locator("#close-page").click();
  await showQam();

  step = "experimental";
  const WITCHER = "The Witcher 2: Assassins of Kings Enhanced Edition";
  const gameRow = (name) => fullPage.locator('[data-page="games"] .field').filter({ has: page.getByText(name, { exact: true }) }).first();
  await openFullPage("games");
  check((await gameRow(WITCHER).innerText()).includes("Luma mod, needs dgVoodoo"), "the list says that a mod needs dgVoodoo");
  await gameRow(WITCHER).click();
  await pageButton("Open mod page").waitFor();
  text = await fullPage.innerText();
  check(text.includes("Needs dgVoodoo") && text.includes("DirectX 9 into DirectX 11"), "so does the game page, by its main button");
  await shot("8e-needs-dgvoodoo");
  await pageButton("Back to all games").click();
  await gameRow("Starfield").waitFor();
  await openFullPage("settings");
  const experimental = fullPage.locator(".toggle", { hasText: "Experimental features" }).locator("input");
  check(await experimental.isChecked(), "experimental features have a setting");
  await experimental.click();
  await openFullPage("games");
  await gameRow("Starfield").waitFor({ state: "detached" });
  check((await gameRow(WITCHER).innerText()).includes("No HDR mod found"), "turned off, non-Steam games and Luma mods are gone");
  await gameRow(WITCHER).click();
  await pageButton("Install ReShade only").waitFor();
  check((await fullPage.innerText()).includes("when Experimental features is on"), "the game page says where its Luma mod went");
  await pageButton("Back to all games").click();
  check((await gameRow("Starfield").count()) === 0, "and the list stays without them");
  await openFullPage("settings");
  await experimental.click();
  await openFullPage("games");
  await gameRow("Starfield").waitFor();
  check(true, "turned on again, they are back");
  await page.locator("#close-page").click();
  await showQam();

  step = "reset all";
  await openFullPage("reset");
  const resetDialog = page.locator(".modal", { hasText: "Reset Proton versions" });
  const dialogToggle = async (label, on) => {
    const input = resetDialog.locator(".toggle", { hasText: label }).first().locator("input");
    if ((await input.isChecked()) !== on) await input.click();
  };
  // Cancelling must not leave anything locked, in the page or the panel.
  await pageButton("Reset…").click();
  await resetDialog.waitFor();
  await resetDialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await resetDialog.waitFor({ state: "detached" });
  await page.waitForTimeout(1500);
  check(!(await pageButton("Reset…").isDisabled()) && (await page.locator(".progress").count()) === 0, "cancelling the dialog leaves nothing locked");

  await page.evaluate((id) => (window.__launchOptions[id] = "-skipintro"), ELDEN);
  await page.evaluate(() => (window.__launchOptions[19680] = "-dx9"));
  await pageButton("Reset…").click();
  await resetDialog.waitFor();
  check((await resetDialog.locator(".toggle", { hasText: "Lies of P" }).locator("input").isChecked()), "games with mods are preselected");
  check((await resetDialog.locator(".toggle", { hasText: "DOOM Eternal" }).count()) === 0, "without Steam settings only games with mods are listed");
  const sections = await resetDialog.locator(".dialog-section").evaluateAll((els) => els.map((e) => e.dataset.section));
  check(sections[0] === "1. What to reset" && /^2\. Games \(\d+ of \d+ selected\)$/.test(sections[1] ?? ""), `the dialog separates what is reset from the games (${sections.join(" | ")})`);
  await dialogToggle("Clear launch options", true);
  await dialogToggle("Reset Proton versions", true);
  check(!(await resetDialog.innerText()).includes("Starfield"), "non-Steam games are not in Reset all games");
  await resetDialog.getByRole("button", { name: "Select none", exact: true }).click();
  check((await resetDialog.innerText()).includes("Pick at least one game."), "the dialog says why Reset is off");
  await dialogToggle("ELDEN RING", true);
  await dialogToggle("Lies of P", true);
  check((await resetDialog.innerText()).includes("Will remove mods, clear launch options and reset the Proton version for 2 games."), "the dialog sums up what Reset will do");
  await resetDialog.getByRole("button", { name: "Reset 2 games", exact: true }).click();
  await waitToast("Reset 2 games");
  await fullPage.locator('[data-page="reset"]').getByText("compatibility tool of 2 games").waitFor();
  check(true, "the Reset page sums up what was done");
  check(((await launchOptions())[ELDEN] ?? "") === "", "Steam settings reset clears launch options");
  check((await page.evaluate(() => window.__compatTools ?? {}))[ELDEN] === "", "Steam settings reset clears the forced compatibility tool");
  check((await launchOptions())[19680] === "-dx9" && (await page.evaluate(() => window.__compatTools ?? {}))[19680] === undefined, "games that were not picked are left alone");
  check(readFileSync(path.join(gameDir, "dxgi.dll")).includes("some other mod"), "reset all leaves files of unknown origin alone");
  check(Object.keys((await state()).installs).length === 0, "reset all removed every HDRDeck install");
  await shot("7-reset-all");
  await openFullPage("updates");
  check(!(await fullPage.innerText()).includes("compatibility tool of 2 games"), "and the other pages do not repeat it");

  step = "what's new";
  const whatsNew = page.locator(".modal", { hasText: "What's new in HDRDeck" });
  await openFullPage("settings");
  await fullPage.locator(".item", { hasText: "How to get HDR in a game" }).locator("button").click();
  const welcome = page.locator(".modal", { hasText: "Welcome to HDRDeck" });
  await welcome.waitFor();
  check((await welcome.innerText()).includes("Hold L1 + R1"), "Settings opens the welcome, which explains HDRDeck");
  await shot("0-welcome");
  await welcome.getByRole("button", { name: "Get started", exact: true }).click();
  await welcome.waitFor({ state: "detached" });
  await page.waitForTimeout(700); // a press right after a dialog is ignored
  await fullPage.locator(".item", { hasText: "The changes of the last versions" }).locator("button").click();
  await whatsNew.waitFor();
  await page.keyboard.press("Escape");
  await whatsNew.waitFor({ state: "detached" });
  check((await fullPage.count()) === 1, "Settings opens the news too, and B closes only that");
  const showNews = fullPage.locator(".item", { hasText: "The changes of the last versions" }).locator("button");
  await showNews.click();
  await whatsNew.waitFor();
  // In one go: on the Deck, the A press that closes the dialog also reaches the button behind it.
  const reopened = await page.evaluate(() => {
    const press = (root, text) => [...root.querySelectorAll("button")].find((b) => b.textContent.trim() === text).click();
    const item = [...document.querySelectorAll(".item")].find((e) => e.textContent.includes("The changes of the last versions"));
    press(document.querySelector(".modal"), "Close");
    item.querySelector("button").click();
    return new Promise((done) => setTimeout(() => done(document.querySelectorAll(".modal").length), 200));
  });
  check(reopened === 0, "the press that closes the news does not open it again");
  await page.waitForTimeout(600);
  await showNews.click();
  await whatsNew.waitFor();
  check(true, "a later press does");
  await shot("9b-whats-new");
  await page.keyboard.press("Escape");
  await whatsNew.waitFor({ state: "detached" });

  step = "toasts";
  const long = (await toasts()).filter((t) => t.length > 42);
  check(long.length === 0, `toasts fit on one line (${long.join(" | ") || "all short"})`);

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
