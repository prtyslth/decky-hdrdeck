import { ButtonItem, DialogBody, Field } from "@decky/ui";
import { useEffect } from "react";
import { BUTTON, checkForUpdates, copyInstallUrl, downloadReshade, refreshModList, updateGames, updatePlugin } from "../actions";
import { Section } from "../layout";
import { clearNews, loadNews } from "../news";
import { useCanSelfUpdate, usePluginUpdate } from "../selfUpdate";
import { ago, newsSignal, plural, useButtonStatus, useSignal } from "../store";
import { Deck } from "../useDeck";
import { StatusRows } from "./common";

export function UpdatesPage({ deck }: { deck: Deck }) {
  const { overview, latestReshade } = deck;
  const cachedReshade = overview?.reshade.cached[0];
  const pluginUpdate = usePluginUpdate(overview?.plugin_update);
  const installed = overview?.installed_count ?? 0;
  // Shown below a button instead of its description; the buttons keep their labels.
  const status = {
    download: useButtonStatus(BUTTON.downloadReshade),
    updateAll: useButtonStatus(BUTTON.updateAll),
    refresh: useButtonStatus(BUTTON.refresh),
    check: useButtonStatus(BUTTON.checkUpdates),
    copy: useButtonStatus(BUTTON.copyUrl),
    updatePlugin: useButtonStatus(BUTTON.updatePlugin),
    updateNews: useButtonStatus(BUTTON.updateNews),
    repair: useButtonStatus(BUTTON.repair),
  };
  const news = useSignal(newsSignal);
  const { broken = [], mod_updates: updates = [], new_mods: newMods = [] } = news ?? {};
  useEffect(() => {
    loadNews();
  }, []);
  const selfUpdate = useCanSelfUpdate(pluginUpdate);
  const pluginStatus = pluginUpdate?.latest
    ? pluginUpdate.update_available
      ? `Version ${pluginUpdate.latest} is available.${selfUpdate ? "" : " Install it in Decky's settings: Developer, Install Plugin from URL."}`
      : "Up to date"
    : pluginUpdate?.error
      ? `Could not check for updates: ${pluginUpdate.error}`
      : undefined;

  return (
    <DialogBody>
      <StatusRows deck={deck} page="updates" />
      {(broken.length > 0 || status.repair) && (
        <Section title="Needs repair">
          {broken.map((g) => (
            <Field key={g.appid} focusable label={g.name} description={g.issues.join(" ")} />
          ))}
          <ButtonItem
            layout="inline"
            label="Repair installs"
            description={status.repair?.text ?? "A game update or Steam's file check changed these. Repair installs the missing files again; replaced files go to the backups."}
            disabled={deck.locked || !broken.length}
            onClick={() => updateGames(broken.map((g) => g.appid), BUTTON.repair)}
          >
            Repair
          </ButtonItem>
        </Section>
      )}
      {(updates.length > 0 || status.updateNews) && (
        <Section title="Mod updates">
          <ButtonItem
            layout="inline"
            label="Newer mods available"
            description={status.updateNews?.text ?? updates.map((g) => g.name).join(", ")}
            disabled={deck.locked || !updates.length}
            onClick={() => updateGames(updates.map((g) => g.appid), BUTTON.updateNews)}
          >
            Update
          </ButtonItem>
        </Section>
      )}
      {newMods.length > 0 && (
        <Section title="New mods">
          {newMods.map((g) => (
            <Field key={g.appid} focusable label={g.name} description={g.mod ?? undefined} />
          ))}
          <ButtonItem
            layout="inline"
            label="Clear this list"
            description="These games had no HDR mod before. Install from the game's page or with Install on several games."
            onClick={clearNews}
          >
            Clear
          </ButtonItem>
        </Section>
      )}
      <Section title="ReShade">
        <Field focusable label="ReShade" description={latestReshade ? `Latest version: ${latestReshade}` : undefined}>
          {cachedReshade ?? "Not downloaded"}
        </Field>
        {(!cachedReshade || (latestReshade !== null && latestReshade !== cachedReshade) || status.download) && (
          <ButtonItem
            layout="inline"
            label="Download the latest ReShade"
            description={status.download?.text ?? "Installed games get it with Update"}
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
            description={status.updateAll?.text ?? `The newest ReShade, RenoDX and Luma mods for ${plural(installed, "game")}`}
            disabled={deck.locked}
            onClick={() => updateGames()}
          >
            Update all
          </ButtonItem>
        )}
      </Section>
      <Section title="HDR mods">
        <Field focusable label="RenoDX mod list" description={overview ? `Updated ${ago(overview.catalog.fetched_at)}` : undefined}>
          {overview ? `${overview.catalog.mods} mods` : ""}
        </Field>
        {overview?.settings.experimental && (
          <Field
            focusable
            label="Luma mod list"
            description={`Updated ${ago(overview.catalog.luma_fetched_at)}. Luma mods are used where RenoDX has no mod for a game.`}
          >
            {`${overview.catalog.luma_mods} mods`}
          </Field>
        )}
        {overview?.catalog.error && <Field focusable label="Mod list update failed" description={overview.catalog.error} />}
        <ButtonItem
          layout="inline"
          label="Refresh mod list and rescan games"
          description={status.refresh?.text ?? "Reads the RenoDX and Luma wikis again and looks at every game folder"}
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
        {pluginUpdate && selfUpdate && (
          <ButtonItem
            layout="inline"
            label="Update HDRDeck"
            description={status.updatePlugin?.text ?? "Decky asks before it installs. Your settings and the mods in your games stay."}
            disabled={deck.locked}
            onClick={() => updatePlugin(pluginUpdate)}
          >
            Update
          </ButtonItem>
        )}
        <ButtonItem
          layout="inline"
          label="Check for HDRDeck updates"
          description={status.check?.text}
          disabled={deck.locked}
          onClick={checkForUpdates}
        >
          Check
        </ButtonItem>
        <ButtonItem
          layout="inline"
          label="Install URL"
          description={status.copy?.text ?? pluginUpdate?.install_url}
          onClick={() => pluginUpdate && copyInstallUrl(pluginUpdate.install_url)}
        >
          Copy
        </ButtonItem>
      </Section>
    </DialogBody>
  );
}
