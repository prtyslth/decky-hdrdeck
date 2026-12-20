import { ButtonItem, DialogBody, Field } from "@decky/ui";
import { deleteAllBackups, resetAllGames } from "../actions";
import { formatSize } from "../GameDetail";
import { Section } from "../layout";
import { plural } from "../store";
import { Deck } from "../useDeck";
import { StatusRows } from "./common";

export function ResetPage({ deck }: { deck: Deck }) {
  const backups = deck.overview?.backups;
  return (
    <DialogBody>
      <StatusRows deck={deck} />
      <Section title="Reset">
        <ButtonItem
          layout="inline"
          label="Reset all games"
          description="Removes ReShade, RenoDX and all other mods from the games you pick and lets Steam verify their files. Can also clear their launch options and forced Proton version. For one game, use Reset game… on its page."
          disabled={deck.locked || deck.scanning}
          onClick={() => resetAllGames(!!deck.overview?.settings.manage_launch_options)}
        >
          Reset…
        </ButtonItem>
      </Section>
      <Section title="Backups">
        {backups && backups.files > 0 ? (
          <ButtonItem
            layout="inline"
            label="Delete all backups"
            description={`${plural(backups.files, "file")}, ${formatSize(backups.bytes)}: files of other installs that HDRDeck moved aside, and files removed by Reset game. Uninstall puts them back until they are deleted.`}
            disabled={deck.locked}
            onClick={() => deleteAllBackups(backups.files, backups.bytes)}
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
