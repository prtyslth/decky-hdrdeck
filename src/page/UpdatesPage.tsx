import { ButtonItem, DialogBody, Field } from "@decky/ui";
import { BUTTON, checkForUpdates, copyInstallUrl, downloadReshade, refreshModList, updateAllGames } from "../actions";
import { Section } from "../layout";
import { ago, plural, useButtonText } from "../store";
import { Deck } from "../useDeck";
import { StatusRows } from "./common";

export function UpdatesPage({ deck }: { deck: Deck }) {
  const { overview, latestReshade } = deck;
  const cachedReshade = overview?.reshade.cached[0];
  const pluginUpdate = overview?.plugin_update;
  const installed = overview?.installed_count ?? 0;
  const text = {
    download: useButtonText(BUTTON.downloadReshade),
    updateAll: useButtonText(BUTTON.updateAll),
    refresh: useButtonText(BUTTON.refresh),
    check: useButtonText(BUTTON.checkUpdates),
    copy: useButtonText(BUTTON.copyUrl),
  };
  const pluginStatus = pluginUpdate?.latest
    ? pluginUpdate.update_available
      ? `Version ${pluginUpdate.latest} is available. Install it in Decky's settings: Developer, Install Plugin from URL.`
      : "Up to date"
    : pluginUpdate?.error
      ? `Could not check for updates: ${pluginUpdate.error}`
      : undefined;

  return (
    <DialogBody>
      <StatusRows deck={deck} page="updates" />
      <Section title="ReShade">
        <Field focusable label="ReShade" description={latestReshade ? `Latest version: ${latestReshade}` : undefined}>
          {cachedReshade ?? "Not downloaded"}
        </Field>
        {(!cachedReshade || (latestReshade !== null && latestReshade !== cachedReshade) || text.download) && (
          <ButtonItem
            layout="inline"
            label="Download the latest ReShade"
            description="Installed games get it with Update"
            disabled={deck.locked}
            onClick={downloadReshade}
          >
            {text.download ?? "Download"}
          </ButtonItem>
        )}
        {installed > 0 && (
          <ButtonItem
            layout="inline"
            label="Update all installed games"
            description={`The newest ReShade, RenoDX and Luma mods for ${plural(installed, "game")}`}
            disabled={deck.locked}
            onClick={updateAllGames}
          >
            {text.updateAll ?? "Update all"}
          </ButtonItem>
        )}
      </Section>
      <Section title="HDR mods">
        <Field focusable label="RenoDX mod list" description={overview ? `Updated ${ago(overview.catalog.fetched_at)}` : undefined}>
          {overview ? `${overview.catalog.mods} mods` : ""}
        </Field>
        <Field
          focusable
          label="Luma mod list"
          description={overview ? `Updated ${ago(overview.catalog.luma_fetched_at)}. Luma mods are used where RenoDX has no mod for a game.` : undefined}
        >
          {overview ? `${overview.catalog.luma_mods} mods` : ""}
        </Field>
        {overview?.catalog.error && <Field focusable label="Mod list update failed" description={overview.catalog.error} />}
        <ButtonItem
          layout="inline"
          label="Refresh mod list and rescan games"
          description="Reads the RenoDX and Luma wikis again and looks at every game folder"
          disabled={deck.locked || deck.scanning}
          onClick={refreshModList}
        >
          {text.refresh ?? "Refresh"}
        </ButtonItem>
      </Section>
      <Section title="HDRDeck">
        <Field focusable label="HDRDeck" description={pluginStatus}>
          {overview?.version ?? ""}
        </Field>
        <ButtonItem layout="inline" label="Check for HDRDeck updates" disabled={deck.locked} onClick={checkForUpdates}>
          {text.check ?? "Check"}
        </ButtonItem>
        <ButtonItem
          layout="inline"
          label="Install URL"
          description={pluginUpdate?.install_url}
          onClick={() => pluginUpdate && copyInstallUrl(pluginUpdate.install_url)}
        >
          {text.copy ?? "Copy"}
        </ButtonItem>
      </Section>
    </DialogBody>
  );
}
