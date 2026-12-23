// What changed, newest first, shown once after an update ("What's new"). The first entry must be
// the version in package.json (tests/test_splash.py checks it). Written for players, one line each.
export interface Release {
  version: string;
  changes: { title: string; text: string }[];
}

export const RELEASES: Release[] = [
  {
    version: "0.19.0",
    changes: [
      { title: "Less to read", text: "What is installed is said once, below the game's name. File names moved to Details on the full page." },
      { title: "Buttons keep their label", text: "How it went is in the line below the button. If something fails, a row below the main button says why." },
      { title: "D-pad", text: "Every text on a game's page can be reached, so nothing is skipped when you scroll." },
      { title: "One way to remove", text: "Uninstall removes what HDRDeck installed. Reset game and removing only the mod are under Advanced options." },
    ],
  },
  {
    version: "0.18.2",
    changes: [{ title: "Plain text again", text: "Installed mods are listed as text below a game's name, without the labels." }],
  },
  {
    version: "0.18.1",
    changes: [
      { title: "Update button", text: "It goes away as soon as the new version is installed, also when the panel stays open." },
    ],
  },
  {
    version: "0.18.0",
    changes: [
      { title: "No more dialogs on their own", text: "Welcome and What's new only open from the Settings page." },
      { title: "Switch to Proton", text: "The page shows one clear step at a time and goes on by itself when Steam has downloaded the Windows version." },
    ],
  },
  {
    version: "0.17.1",
    changes: [
      { title: "Switch to Proton", text: "It no longer depends on a list that newer Steam versions don't give out. If it still fails, the page says what was tried." },
    ],
  },
  {
    version: "0.17.0",
    changes: [
      { title: "Experimental features", text: "Luma mods and non-Steam games are off until you turn them on in Settings. What you installed stays." },
      { title: "Luma as the main button", text: "With them on, a game that only has a Luma mod offers it right away." },
      { title: "dgVoodoo and DXVK", text: "The game page says when a mod needs a DirectX wrapper, and when Proton already has it." },
      { title: "The Witcher 2 and Vanquish", text: "Installing only ReShade now uses the file name these games load." },
      { title: "What is installed", text: "The line under a game's name lists it all, like ReShade 6.6.2, RenoDX, HelixSR." },
    ],
  },
  {
    version: "0.16.0",
    changes: [
      { title: "Clearer game page", text: "It opens on the main button, like Install or Update. The mod's details and the rarer actions follow below." },
      { title: "Game icon", text: "The game page shows the game's icon and what is installed at the top." },
    ],
  },
  {
    version: "0.15.0",
    changes: [
      { title: "Needs Proton", text: "Games with a Linux version, like Hollow Knight: Silksong, are listed when their Windows version has an HDR mod." },
      { title: "Switch to Proton", text: "One press on the game's page sets the newest stable Proton, and Steam downloads the Windows version." },
    ],
  },
  {
    version: "0.14.0",
    changes: [
      { title: "What's new", text: "This window: it shows once after each update. Help opens it again." },
      { title: "Welcome", text: "The first time HDRDeck opens, it explains how to get HDR in a game." },
    ],
  },
  {
    version: "0.13.0",
    changes: [
      { title: "Non-Steam games", text: "Windows games you added to Steam yourself are listed too, if the game has a folder of its own." },
    ],
  },
  {
    version: "0.12.0",
    changes: [
      { title: "Update HDRDeck with one press", text: "When a new version is out, press Update HDRDeck and confirm in Decky's window." },
      { title: "Did HDR work?", text: "Asked once after the first launch with a new mod. If you answer No, HDRDeck checks what went wrong." },
      { title: "Shorter panel", text: "What needs fixing comes first, and the anti-cheat warning shows once." },
    ],
  },
];
