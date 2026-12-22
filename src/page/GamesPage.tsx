import { ButtonItem, DialogBody, Field, Focusable, ToggleField } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import { installSeveral } from "../actions";
import { bulkCandidates } from "../BulkInstallModal";
import { closeSections } from "../Collapsible";
import { FaChevronRight } from "react-icons/fa";
import { GameSummary } from "../backend";
import { GameDetail } from "../GameDetail";
import { GameIcon, GameTitle, ModStatus } from "../GameIcon";
import { PRIMARY_CLASS, Section } from "../layout";
import { Progress } from "../Progress";
import { onGameChanged } from "../QuickAccess";
import { closedByPress, groupGames, hasMod, plural, runningAppId } from "../store";
import { Deck } from "../useDeck";
import { StatusRows, pageState } from "./common";

/** Every game, grouped like the panel's list; a game opens the same page as in the panel. */
export function GamesPage({ deck }: { deck: Deck }) {
  const [game, setGameState] = useState(pageState.game);
  const [filterMods, setFilterMods] = useState(pageState.onlyWithMods);
  const setGame = (appid: number | null) => {
    if (appid === null) {
      pageState.lastGame = pageState.game;
      // The next game opens with its sections closed.
      closeSections("game-");
      returning.current = true;
    }
    pageState.game = appid;
    setGameState(appid);
  };
  const { overview, games } = deck;
  const settings = overview?.settings;
  const gameView = useRef<HTMLDivElement>(null);
  const listView = useRef<HTMLDivElement>(null);
  const returning = useRef(false);
  const showingGame = game !== null && !!settings && !!overview && !!games?.some((g) => g.appid === game);

  // Changes when Steam brought the Windows version: the page is a new one then, with a new main button.
  const hasExe = games?.find((g) => g.appid === game)?.has_exe;

  useEffect(() => {
    if (!showingGame) return;
    pageState.closeGame = () => setGame(null);
    // The row that opened the game is gone and Steam moves the focus to the sidebar. Put it on
    // the game's main button instead; Steam follows the focus of the page's elements. Until the
    // game is read, that is the back button, and the focus moves on unless the user did.
    let tries = 0;
    let first: HTMLElement | null = null;
    const timer = setInterval(() => {
      const doc = gameView.current?.ownerDocument; // Steam's window, not the one plugins run in
      if (!doc) return;
      const moved = first?.isConnected && doc.activeElement !== first && doc.activeElement !== doc.body;
      const main = gameView.current?.querySelector<HTMLElement>(`.${PRIMARY_CLASS} button:not([disabled])`);
      if (main && !moved) main.focus();
      if (main || moved || ++tries > 60) return clearInterval(timer);
      if (!first) {
        first = gameView.current?.querySelector<HTMLElement>("button:not([disabled])") ?? null;
        first?.focus();
      }
    }, 50);
    return () => {
      clearInterval(timer);
      pageState.closeGame = null;
    };
  }, [showingGame, game, hasExe]);

  useEffect(() => {
    if (game !== null || !returning.current) return;
    returning.current = false;
    // Back from a game: its row is new, and Steam would put the focus on the sidebar. Focus the row.
    const timer = setTimeout(() => {
      const row = listView.current?.querySelector<HTMLElement>(`.hdrdeck-game-${pageState.lastGame}`);
      const target = row?.matches("[tabindex]") ? row : row?.querySelector<HTMLElement>("[tabindex]") ?? row;
      target?.focus();
    }, 50);
    return () => clearTimeout(timer);
  }, [game]);

  if (showingGame && game !== null && settings && overview) {
    const back = () => setGame(null);
    const summary = games?.find((g) => g.appid === game);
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
          <StatusRows deck={deck} page="games" lastAction={false} />
          <Section>
            <ButtonItem layout="below" onClick={back}>
              Back to all games
            </ButtonItem>
            {summary && (
              // Like the panel's header: icon, name and what is installed.
              <Field
                label={<GameTitle name={summary.name} status={<ModStatus game={summary} />} />}
                icon={<GameIcon appid={game} size={48} />}
                bottomSeparator="none"
              />
            )}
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
  const bulkCount = bulkCandidates(games ?? []).length;
  const running = visible.find((g) => g.appid === runningAppId());
  const row = (g: GameSummary) => (
    <Field
      key={g.appid}
      className={`hdrdeck-game-${g.appid}`}
      label={g.name}
      icon={<GameIcon appid={g.appid} size={32} />}
      description={<ModStatus game={g} warnAnticheat />}
      focusable
      highlightOnFocus
      preferredFocus={g.appid === pageState.lastGame}
      onActivate={() => {
        closedByPress(); // the game's main button gets the focus right away
        setGame(g.appid);
      }}
      childrenContainerWidth="min"
    >
      <FaChevronRight />
    </Field>
  );

  const content = (
    <>
      <StatusRows deck={deck} page="games" lastAction={false} />
      <Section>
        {bulkCount > 0 && (
          <ButtonItem
            layout="inline"
            label="Install on several games"
            description={`${plural(bulkCount, "game")} without HDRDeck ${bulkCount === 1 ? "has" : "have"} a mod. Pick them from a checklist; games with anti-cheat, files to move or a generic mod are not ticked.`}
            disabled={deck.locked || !settings}
            onClick={() => installSeveral(games ?? [], !!settings?.manage_launch_options)}
          >
            Choose…
          </ButtonItem>
        )}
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
        <Focusable ref={listView} autoFocus>
          {content}
        </Focusable>
      ) : (
        content
      )}
    </DialogBody>
  );
}
