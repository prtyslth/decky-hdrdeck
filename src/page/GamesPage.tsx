import { ButtonItem, DialogBody, Field, Focusable, ToggleField } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import { FaChevronRight } from "react-icons/fa";
import { GameSummary } from "../backend";
import { GameDetail } from "../GameDetail";
import { GameIcon } from "../GameIcon";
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
    if (appid === null) pageState.lastGame = pageState.game;
    pageState.game = appid;
    setGameState(appid);
  };
  const { overview, games } = deck;
  const settings = overview?.settings;
  const gameView = useRef<HTMLDivElement>(null);
  const showingGame = game !== null && !!settings && !!overview && !!games?.some((g) => g.appid === game);

  useEffect(() => {
    if (!showingGame) return;
    pageState.closeGame = () => setGame(null);
    // The row that opened the game is gone and Steam moves the focus to the sidebar. Put it on
    // the game's first button instead; Steam follows the focus of the page's elements.
    const timer = setTimeout(() => gameView.current?.querySelector<HTMLElement>("button:not([disabled]), input")?.focus(), 50);
    return () => {
      clearTimeout(timer);
      pageState.closeGame = null;
    };
  }, [showingGame, game]);

  if (showingGame && game !== null && settings && overview) {
    const back = () => setGame(null);
    return (
      <DialogBody>
        <Focusable
          ref={gameView}
          autoFocus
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
      icon={<GameIcon appid={g.appid} size={32} />}
      description={gameStatus(g)}
      focusable
      highlightOnFocus
      preferredFocus={g.appid === pageState.lastGame}
      onActivate={() => setGame(g.appid)}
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
