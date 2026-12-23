import { ButtonItem, DialogBody, Field } from "@decky/ui";
import { BUTTON, deleteAllBackups, resetAllGames, uninstallSeveral } from "../actions";
import { formatSize } from "../GameDetail";
import { Section } from "../layout";
import { plural, useButtonStatus } from "../store";
import { Deck } from "../useDeck";
import { StatusRows } from "./common";

export function ResetPage({ deck }: { deck: Deck }) {
  const backups = deck.overview?.backups;
  const installed = (deck.games ?? []).filter((g) => g.installed).length;
  const deleteStatus = useButtonStatus(BUTTON.deleteAllBackups);
  return (
    <DialogBody>
      <StatusRows deck={deck} page="reset" />
      <Section title="Reset">
        <ButtonItem
          layout="inline"
          label="Reset all games"
          description="Removes ReShade, RenoDX and all other mods from the games you pick and lets Steam verify their files. Can also clear their launch options and forced Proton version. For one game, use Reset game… under Advanced options on its page."
          disabled={deck.locked || deck.scanning}
          onClick={() => resetAllGames(!!deck.overview?.settings.manage_launch_options)}
        >
          Reset…
        </ButtonItem>
        {installed > 0 && (
          <ButtonItem
            layout="inline"
            label="Uninstall from several games"
            description={`${plural(installed, "game")} ${installed === 1 ? "has" : "have"} HDRDeck. Removes only what HDRDeck installed and puts back the files it moved aside; other mods stay.`}
            disabled={deck.locked || deck.scanning}
            onClick={() => uninstallSeveral(deck.games ?? [], !!deck.overview?.settings.manage_launch_options)}
          >
            Choose…
          </ButtonItem>
        )}
      </Section>
      <Section title="Backups">
        {(backups && backups.files > 0) || deleteStatus ? (
          <ButtonItem
            layout="inline"
            label="Delete all backups"
            description={deleteStatus?.text ?? `${plural(backups?.files ?? 0, "file")}, ${formatSize(backups?.bytes ?? 0)}: files of other installs that HDRDeck moved aside, and files removed by Reset game. Uninstall puts them back until they are deleted.`}
            disabled={deck.locked || !backups?.files}
            onClick={() => backups && deleteAllBackups(backups.files, backups.bytes)}
          >
            Delete
          </ButtonItem>
        ) : (
          <Field
            focusable
            label="Backups"
            description="Files of other installs that HDRDeck moves aside, and files removed by Reset game, are kept until you delete them here."
          >
            None
          </Field>
        )}
      </Section>
    </DialogBody>
  );
}
