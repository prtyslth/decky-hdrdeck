// The Quick Access panel: the current game. The gear in its header opens the full-screen page.
import { ButtonItem, Field, Navigation } from "@decky/ui";
import { useEffect, useState } from "react";
import { BUTTON, copyInstallUrl, updatePlugin } from "./actions";
import { closeSections } from "./Collapsible";
import { GameDetail, forgetNotes } from "./GameDetail";
import { GameIcon, GameTitle } from "./GameIcon";
import { GamePicker } from "./GamePicker";
import { Info, Row, Section } from "./layout";
import { Progress } from "./Progress";
import { useCanSelfUpdate, usePluginUpdate } from "./selfUpdate";
import { PAGE_ROUTE, bumpData, modStatus, runningAppId, useButtonStatus } from "./store";
import type { Outcome } from "./store";
import { loadGames, loadOverview, useDeck } from "./useDeck";

// The panel is re-mounted every time it opens; remember what the user picked.
let lastSelected: number | null = null;
let lastAutoSelected: number | null = null;
/** How long the panel shows a problem after it came up. */
const PROBLEM_MS = 60_000;
let problemSeen: { value: Outcome; at: number } | null = null;

/** `value` while it is new (changed less than `ms` ago); remembered across panel re-mounts. */
function useRecent(value: Outcome | null, ms: number): Outcome | null {
  const [, rerender] = useState(0);
  if (value && value !== problemSeen?.value) problemSeen = { value, at: Date.now() };
  const left = value && problemSeen ? problemSeen.at + ms - Date.now() : 0;
  useEffect(() => {
    if (left <= 0) return;
    const timer = setTimeout(() => rerender((n) => n + 1), left + 50);
    return () => clearTimeout(timer);
  }, [value, left > 0]);
  return left > 0 ? value : null;
}

/** Opens the full-screen HDRDeck page (all games, updates, settings). */
export function openPage() {
  Navigation.Navigate(PAGE_ROUTE);
  Navigation.CloseSideMenus();
}

export function onGameChanged() {
  loadOverview();
  loadGames();
  bumpData(); // the page may show the same game
}

export function QuickAccess() {
  const deck = useDeck();
  const { overview, games } = deck;
  const [selected, setSelected] = useState<number | null>(lastSelected);
  const copyStatus = useButtonStatus(BUTTON.copyUrl);
  const updateStatus = useButtonStatus(BUTTON.updatePlugin);

  const select = (appid: number | null) => {
    // Another game opens with its sections (Details, Advanced options) closed.
    if (appid !== lastSelected) {
      closeSections("game-");
      forgetNotes();
    }
    lastSelected = appid;
    setSelected(appid);
  };

  useEffect(() => {
    if (!games) return;
    // Jump to the game that is running right now (once per launched game).
    const running = runningAppId();
    if (running && running !== lastAutoSelected && games.some((g) => g.appid === running)) {
      lastAutoSelected = running;
      select(running);
    } else if (lastSelected !== null && !games.some((g) => g.appid === lastSelected)) {
      select(null);
    }
  }, [games]);

  const current = games?.find((g) => g.appid === selected) ?? null;
  // What failed, for a while; the full page keeps it, and says how batch actions ended.
  const problem = useRecent(deck.outcome?.problem ? deck.outcome : null, PROBLEM_MS);
  const settings = overview?.settings;
  const pluginUpdate = usePluginUpdate(overview?.plugin_update);
  const selfUpdate = useCanSelfUpdate(pluginUpdate);

  return (
    <>
      <Section title="Game">
        {games === null ? (
          <Progress label="Looking for games…" />
        ) : games.length === 0 ? (
          <Info
            label="No Windows games found"
            description="Games that run natively on Linux cannot use ReShade. Force Proton in their compatibility settings."
          />
        ) : (
          <>
            {current && (
              // The chosen game as a header: icon, name and what is installed.
              <Row>
                <Field
                  // Anti-cheat has its own row right below.
                  label={<GameTitle name={current.name} status={modStatus(current)} />}
                  icon={<GameIcon appid={current.appid} size={40} />}
                  bottomSeparator="none"
                />
              </Row>
            )}
            <Row>
              <GamePicker games={games} selected={selected} onPick={select} />
            </Row>
          </>
        )}
        {deck.progressLabel && <Progress label={deck.progressLabel} fraction={deck.progressFraction} />}
      </Section>

      {selected !== null && settings && overview && (
        <GameDetail
          key={selected}
          appid={selected}
          settings={settings}
          downloadsDir={overview.downloads_dir}
          locked={deck.locked}
          setBusy={deck.setBusy}
          refresh={deck.version}
          onChanged={onGameChanged}
        />
      )}

      {(problem || pluginUpdate?.update_available) && (
        <Section title="HDRDeck">
          {problem && <Info label={problem.title} description={problem.text} />}
          {pluginUpdate?.update_available && (
            <>
              <Info
                label="HDRDeck update available"
                description={
                  `Version ${pluginUpdate.latest} is out (you have ${pluginUpdate.current}).` +
                  (selfUpdate ? "" : " Install it in Decky's settings: Developer, Install Plugin from URL.")
                }
              />
              <Row>
                {selfUpdate ? (
                  <ButtonItem layout="below" description={updateStatus?.text} disabled={deck.locked} onClick={() => updatePlugin(pluginUpdate)}>
                    Update HDRDeck
                  </ButtonItem>
                ) : (
                  <ButtonItem layout="below" description={copyStatus?.text} onClick={() => copyInstallUrl(pluginUpdate.install_url)}>
                    Copy install URL
                  </ButtonItem>
                )}
              </Row>
            </>
          )}
        </Section>
      )}
    </>
  );
}
