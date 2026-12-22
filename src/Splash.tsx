// The Welcome and What's new dialogs, opened from the Settings page.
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
import { RELEASES, Release } from "./releaseNotes";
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
        {row("2. Press Install", "ReShade and the matching RenoDX mod go into the game. Uninstall takes them out again.")}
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
