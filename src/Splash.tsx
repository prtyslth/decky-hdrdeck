// The dialog shown once when HDRDeck is first opened (Welcome) and once after an update (What's new).
import {
  DialogBody,
  DialogBodyText,
  DialogButtonPrimary,
  DialogControlsSection,
  DialogControlsSectionHeader,
  DialogFooter,
  DialogHeader,
  Field,
  ModalRoot,
  showModal,
} from "@decky/ui";
import { Splash, splashSeen } from "./backend";
import { RELEASES, Release, releasesSince } from "./releaseNotes";
import { closedByPress } from "./store";

interface ModalProps {
  closeModal?: () => void;
}

const close = (closeModal?: () => void) => {
  closedByPress();
  closeModal?.();
};

// Every row takes the focus, so the D-pad scrolls through the text.
const row = (title: string, text: string) => <Field key={title} focusable label={title} description={text} />;

function WelcomeModal({ gamepad, closeModal }: ModalProps & { gamepad: boolean }) {
  return (
    <ModalRoot closeModal={closeModal}>
      <DialogHeader>Welcome to HDRDeck</DialogHeader>
      <DialogBody>
        <DialogBodyText>HDRDeck adds HDR to your games. It finds the right mod for each game and installs it.</DialogBodyText>
        {row("1. Select a game", "Games with an HDR mod are listed in their own group. A running game is selected by itself.")}
        {row("2. Press Install", "ReShade and the matching RenoDX or Luma mod go into the game. Uninstall takes them out again.")}
        {row(
          "3. Start the game",
          "Turn on HDR in the game's options as its page in HDRDeck says. " +
            (gamepad ? "Hold L1 + R1 and press ☰ to open the mod's settings. " : "Press Home to open the mod's settings. ") +
            "You need a Steam Deck OLED or an HDR display.",
        )}
        {row("Online games", "Mods can get you banned in games with anti-cheat. HDRDeck warns you about the ones it knows. Only use mods in single-player.")}
        {row("All games and settings", "The gear at the top of the panel opens every game, updates, settings and help.")}
      </DialogBody>
      <DialogFooter>
        <DialogButtonPrimary onClick={() => close(closeModal)}>Get started</DialogButtonPrimary>
      </DialogFooter>
    </ModalRoot>
  );
}

function WhatsNewModal({ releases, closeModal }: ModalProps & { releases: Release[] }) {
  return (
    <ModalRoot closeModal={closeModal}>
      <DialogHeader>What's new in HDRDeck</DialogHeader>
      <DialogBody>
        {releases.map((r) => (
          <DialogControlsSection key={r.version}>
            <DialogControlsSectionHeader>{`Version ${r.version}`}</DialogControlsSectionHeader>
            {r.changes.map((c) => row(c.title, c.text))}
          </DialogControlsSection>
        ))}
      </DialogBody>
      <DialogFooter>
        <DialogButtonPrimary onClick={() => close(closeModal)}>Close</DialogButtonPrimary>
      </DialogFooter>
    </ModalRoot>
  );
}

export function showWelcome(gamepad: boolean) {
  showModal(<WelcomeModal gamepad={gamepad} />);
}

export function showWhatsNew(releases: Release[] = RELEASES.slice(0, 3)) {
  showModal(<WhatsNewModal releases={releases} />);
}

// Opening a dialog re-creates the panel, which must not open the next one.
let shown = false;

/** Shows what is due, once. It counts as seen when it opens, so it can never keep coming back. */
export function showSplash(splash: Splash | null, gamepad: boolean) {
  if (!splash || shown) return;
  shown = true;
  splashSeen().catch((e) => console.error("[HDRDeck] splash_seen failed", e));
  if (splash.kind === "welcome") showWelcome(gamepad);
  else {
    const releases = releasesSince(splash.since);
    if (releases.length) showWhatsNew(releases);
  }
}
