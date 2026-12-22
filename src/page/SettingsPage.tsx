import { ButtonItem, DialogBody, ToggleField } from "@decky/ui";
import { Section } from "../layout";
import { Progress } from "../Progress";
import { showWelcome, showWhatsNew } from "../Splash";
import { isSamePress } from "../store";
import { Deck, changeSetting } from "../useDeck";

export function SettingsPage({ deck }: { deck: Deck }) {
  const settings = deck.overview?.settings;
  if (!settings) {
    return (
      <DialogBody>
        <Section>
          <Progress label="Loading…" />
        </Section>
      </DialogBody>
    );
  }
  return (
    <DialogBody>
      <Section title="Installing">
        <ToggleField
          label="Set Steam launch options"
          description="Adds WINEDLLOVERRIDES when ReShade's DLL name needs it (dinput8, opengl32, …). dxgi, d3d9, d3d11 and d3d12 load without it."
          checked={settings.manage_launch_options}
          onChange={(v) => changeSetting({ manage_launch_options: v })}
        />
        <ToggleField
          label="Use RHI game fixes"
          description="Name mappings, install folders and API hints from RHI's public manifest"
          checked={settings.use_rhi_manifest}
          onChange={(v) => changeSetting({ use_rhi_manifest: v })}
        />
      </Section>
      <Section title="In the game">
        <ToggleField
          label="Open ReShade with the controller"
          description="Hold L1 + R1 and press ☰ to open the ReShade menu, then move around in it with the controller. The game still gets the button presses, so pause it first."
          disabled={deck.locked}
          checked={settings.reshade_gamepad}
          onChange={(v) => changeSetting({ reshade_gamepad: v })}
        />
      </Section>
      <Section title="Notifications">
        <ToggleField
          label="Tell me about mod news"
          description="A notification when a game gets an HDR mod, an installed mod has an update, or a game update breaks an install. The Updates page always lists them."
          checked={settings.notify_news}
          onChange={(v) => changeSetting({ notify_news: v })}
        />
      </Section>
      <Section title="Game list">
        <ToggleField
          label="Show games without a Windows .exe"
          description="Games that run natively on Linux need Proton forced before ReShade can work"
          checked={settings.show_all_games}
          onChange={(v) => changeSetting({ show_all_games: v })}
        />
      </Section>
      <Section title="Experimental">
        <ToggleField
          label="Experimental features"
          description="Luma mods, for games without a RenoDX mod, and games you added to Steam yourself. Both are less tested. Turning this off keeps what is installed."
          disabled={deck.locked}
          checked={settings.experimental}
          onChange={(v) => changeSetting({ experimental: v })}
        />
      </Section>
      <Section title="About HDRDeck">
        <ButtonItem layout="inline" label="What's new" description="The changes of the last versions" onClick={() => isSamePress() || showWhatsNew()}>
          Show
        </ButtonItem>
        <ButtonItem layout="inline" label="Welcome" description="How to get HDR in a game" onClick={() => isSamePress() || showWelcome(settings.reshade_gamepad)}>
          Show
        </ButtonItem>
      </Section>
    </DialogBody>
  );
}
