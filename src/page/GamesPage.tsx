import { ButtonItem, DialogBody, Field, Focusable, ToggleField } from "@decky/ui";
import { useState } from "react";
import { FaChevronRight } from "react-icons/fa";
import { GameSummary } from "../backend";
import { GameDetail } from "../GameDetail";
import { Section } from "../layout";
import { Progress } from "../Progress";
import { onGameChanged } from "../QuickAccess";
import { gameStatus, groupGames, hasMod, runningAppId } from "../store";
import { Deck } from "../useDeck";
import { StatusRows, pageState } from "./common";

/** Every game, grouped like the panel's list; a game opens the same page as in the panel. */
export function GamesPage({ deck }: { deck: Deck }) {
  const [game, setGameState] = useState(pageState.game);
  const [filterMods, setFilterMods] = useState(pageState.onlyWithMods);
  const setGame = (appid: number | null) => {
    pageState.game = appid;
    setGameState(appid);
  };
  const { overview, games } = deck;
  const settings = overview?.settings;

  if (game !== null && settings && overview && games?.some((g) => g.appid === game)) {
    const back = () => setGame(null);
    return (
      <DialogBody>
        <Focusable
          onCancelButton={(evt) => {
            // B goes back to the list here; without this it could also leave HDRDeck.
            evt.stopPropagation();
            back();
          }}
          onCancelActionDescription="All games"
        >
          <StatusRows deck={deck} lastAction={false} />
          <Section>
            <ButtonItem layout="below" onClick={back}>
              Back to all games
            </ButtonItem>
          </Section>
          <GameDetail
            key={game}
            appid={game}
            settings={settings}
            downloadsDir={overview.downloads_dir}
            locked={deck.locked}
            setBusy={deck.setBusy}
            refresh={deck.version}
            onChanged={onGameChanged}
          />
        </Focusable>
      </DialogBody>
    );
  }

  const visible = (games ?? []).filter((g) => !filterMods || hasMod(g));
  const running = visible.find((g) => g.appid === runningAppId());
  const row = (g: GameSummary) => (
    <Field
      key={g.appid}
      label={g.name}
      description={gameStatus(g)}
      focusable
      highlightOnFocus
      onActivate={() => setGame(g.appid)}
      childrenContainerWidth="min"
    >
      <FaChevronRight />
    </Field>
  );

  return (
    <DialogBody>
      <StatusRows deck={deck} lastAction={false} />
      <Section>
        <ToggleField
          label="Only games with a RenoDX mod"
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
    </DialogBody>
  );
}
