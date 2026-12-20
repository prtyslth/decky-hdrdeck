import { ButtonItem, DialogBody, Field } from "@decky/ui";
import { checkForUpdates, copyInstallUrl, downloadReshade, refreshModList, updateAllGames } from "../actions";
import { Section } from "../layout";
import { ago, plural } from "../store";
import { Deck } from "../useDeck";
import { StatusRows } from "./common";

export function UpdatesPage({ deck }: { deck: Deck }) {
  const { overview, latestReshade } = deck;
  const cachedReshade = overview?.reshade.cached[0];
  const pluginUpdate = overview?.plugin_update;
  const installed = overview?.installed_count ?? 0;
  const pluginStatus = pluginUpdate?.latest
    ? pluginUpdate.update_available
      ? `Version ${pluginUpdate.latest} is available. Install it in Decky's settings: Developer, Install Plugin from URL.`
      : "Up to date"
    : pluginUpdate?.error
      ? `Could not check for updates: ${pluginUpdate.error}`
      : undefined;

  return (
    <DialogBody>
      <StatusRows deck={deck} />
      <Section title="ReShade">
        <Field focusable label="ReShade" description={latestReshade ? `Latest version: ${latestReshade}` : undefined}>
          {cachedReshade ?? "Not downloaded"}
        </Field>
        {(!cachedReshade || (latestReshade !== null && latestReshade !== cachedReshade)) && (
          <ButtonItem
            layout="inline"
            label="Download the latest ReShade"
            description="Installed games get it with Update"
            disabled={deck.locked}
            onClick={downloadReshade}
          >
            Download
          </ButtonItem>
        )}
        {installed > 0 && (
          <ButtonItem
            layout="inline"
            label="Update all installed games"
            description={`The newest ReShade and RenoDX mods for ${plural(installed, "game")}`}
            disabled={deck.locked}
            onClick={updateAllGames}
          >
            Update all
          </ButtonItem>
        )}
      </Section>
      <Section title="RenoDX mods">
        <Field focusable label="RenoDX mod list" description={overview ? `Updated ${ago(overview.catalog.fetched_at)}` : undefined}>
          {overview ? `${overview.catalog.mods} mods` : ""}
        </Field>
        {overview?.catalog.error && <Field focusable label="Mod list update failed" description={overview.catalog.error} />}
        <ButtonItem
          layout="inline"
          label="Refresh mod list and rescan games"
          description="Reads the RenoDX wiki again and looks at every game folder"
          disabled={deck.locked || deck.scanning}
          onClick={refreshModList}
        >
          Refresh
        </ButtonItem>
      </Section>
      <Section title="HDRDeck">
        <Field focusable label="HDRDeck" description={pluginStatus}>
          {overview?.version ?? ""}
        </Field>
        <ButtonItem layout="inline" label="Check for HDRDeck updates" disabled={deck.locked} onClick={checkForUpdates}>
          Check
        </ButtonItem>
        <ButtonItem
          layout="inline"
          label="Install URL"
          description={pluginUpdate?.install_url}
          onClick={() => pluginUpdate && copyInstallUrl(pluginUpdate.install_url)}
        >
          Copy
        </ButtonItem>
      </Section>
    </DialogBody>
  );
}
