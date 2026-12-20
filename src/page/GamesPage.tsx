import { DialogBody, Field, Focusable, ToggleField } from "@decky/ui";
import { useState } from "react";
import { FaChevronRight } from "react-icons/fa";
import { GameSummary } from "../backend";
import { GameIcon } from "../GameIcon";
import { Section } from "../layout";
import { Progress } from "../Progress";
import { gameStatus, groupGames, hasMod, runningAppId } from "../store";
import { Deck } from "../useDeck";
import { StatusRows, pageState } from "./common";
import { openGamePage } from "./GameRoutePage";

/** Every game, grouped like the panel's list; a game opens its own page (GameRoutePage). */
export function GamesPage({ deck }: { deck: Deck }) {
  const [filterMods, setFilterMods] = useState(pageState.onlyWithMods);
  const { games } = deck;

  const visible = (games ?? []).filter((g) => !filterMods || hasMod(g));
  const running = visible.find((g) => g.appid === runningAppId());
  const row = (g: GameSummary) => (
    <Field
      key={g.appid}
      label={g.name}
      icon={<GameIcon appid={g.appid} size={32} />}
      description={gameStatus(g)}
      focusable
      highlightOnFocus
      preferredFocus={g.appid === pageState.lastGame}
      onActivate={() => openGamePage(g.appid)}
      childrenContainerWidth="min"
    >
      <FaChevronRight />
    </Field>
  );

  const content = (
    <>
      <StatusRows deck={deck} lastAction={false} />
      <Section>
        <ToggleField
          label="Only games with an HDR mod"
          description="Games with mods installed stay in the list"
          checked={filterMods}
          onChange={(v) => {
            pageState.onlyWithMods = v;
            setFilterMods(v);
          }}
        />
      </Section>
      {games === null && (
        <Section>
          <Progress label="Looking for games…" />
        </Section>
      )}
      {games?.length === 0 && (
        <Section>
          <Field
            focusable
            label="No Windows games found"
            description="Games that run natively on Linux cannot use ReShade. Force Proton in their compatibility settings."
          />
        </Section>
      )}
      {running && <Section title="Running now">{row(running)}</Section>}
      {groupGames(visible).map(([label, list]) => (
        <Section key={label} title={`${label} (${list.length})`}>
          {list.map(row)}
        </Section>
      ))}
    </>
  );
  return (
    <DialogBody>
      {pageState.lastGame !== null ? (
        // Back from a game: the focus goes to its row (preferredFocus), not to the sidebar.
        <Focusable autoFocus>{content}</Focusable>
      ) : (
        content
      )}
    </DialogBody>
  );
}
