import { ButtonItem, DialogBody, Field, Navigation } from "@decky/ui";
import { showWelcome, showWhatsNew } from "../Splash";
import { Section } from "../layout";
import { isSamePress } from "../store";
import { Deck } from "../useDeck";

const MANUAL_URL = "https://github.com/prtyslth/decky-hdrdeck#readme";

export function HelpPage({ deck }: { deck: Deck }) {
  const gamepad = deck.overview?.settings.reshade_gamepad ?? true;
  return (
    <DialogBody>
      <Section title="In the game">
        <Field
          focusable
          label="In-game menu"
          description={
            (gamepad ? "Hold L1 + R1 and press ☰ to open ReShade and the HDR mod, or press Home. " : "Press Home to open ReShade and the HDR mod. ") +
            "Home can be bound to a back button in the game's controller layout."
          }
        />
        <Field
          focusable
          label="RenoDX settings"
          description="In ReShade's Add-ons tab: peak brightness, game brightness, UI brightness and the mod's own options."
        />
        <Field
          focusable
          label="Luma mods"
          description="Experimental, turn them on in Settings. Some games have a Luma mod instead of a RenoDX one. Its settings are in the Add-ons tab too. It brings its own ReShade build, which is updated with the mod."
        />
        <Field
          focusable
          label="HDR"
          description="Needs a Steam Deck OLED or an HDR TV or monitor, with HDR turned on in Steam's display settings."
        />
      </Section>
      <Section title="Good to know">
        <Field focusable label="Online games" description="ReShade add-ons can trigger anti-cheat. Use them in single-player only." />
        <Field
          focusable
          label="MAKO, lsfg-vk, Decky Framegen"
          description="Games that start through these plugins can lose HDR or ReShade. Other plugins lists what to change."
        />
        <Field
          focusable
          label="Non-Steam games"
          description="Experimental, turn them on in Settings. Games you added to Steam yourself are listed if the entry starts the game's .exe and the game has a folder of its own. Force Proton for them in Steam."
        />
        <Field
          focusable
          label="Game updates"
          description="A game update can remove or replace installed files. HDRDeck tells you, and Repair on the Updates page puts them back."
        />
      </Section>
      <Section title="About">
        <Field focusable label="Version">
          {deck.overview?.version ?? ""}
        </Field>
        <ButtonItem layout="inline" label="What's new" description="The changes of the last versions" onClick={() => isSamePress() || showWhatsNew()}>
          Show
        </ButtonItem>
        <ButtonItem layout="inline" label="Welcome" description="How to get HDR in a game" onClick={() => isSamePress() || showWelcome(gamepad)}>
          Show
        </ButtonItem>
        <ButtonItem
          layout="inline"
          label="Manual"
          description="HDRDeck's README on GitHub"
          onClick={() => Navigation.NavigateToExternalWeb(MANUAL_URL)}
        >
          Open
        </ButtonItem>
      </Section>
    </DialogBody>
  );
}
