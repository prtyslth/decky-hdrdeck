// The Quick Access panel: the current game. The gear in its header opens the full-screen page.
import { ButtonItem, Field, Navigation } from "@decky/ui";
import { useEffect, useState } from "react";
import { BUTTON, copyInstallUrl, updatePlugin } from "./actions";
import { closeSections } from "./Collapsible";
import { GameDetail } from "./GameDetail";
import { GameIcon, GameTitle } from "./GameIcon";
import { GamePicker } from "./GamePicker";
import { Row, Section } from "./layout";
import { Progress } from "./Progress";
import { showSplash } from "./Splash";
import { useCanSelfUpdate } from "./selfUpdate";
import { PAGE_ROUTE, bumpData, modStatus, runningAppId, useButtonText } from "./store";
import { loadGames, loadOverview, useDeck } from "./useDeck";

// The panel is re-mounted every time it opens; remember what the user picked.
let lastSelected: number | null = null;
let lastAutoSelected: number | null = null;
/** How long the panel shows "Last action" after it changed. */
const LAST_ACTION_MS = 60_000;
let lastActionSeen: { text: string; at: number } | null = null;

/** `value` while it is new (changed less than `ms` ago); remembered across panel re-mounts. */
function useRecent(value: string | null, ms: number): string | null {
  const [, rerender] = useState(0);
  if (value && value !== lastActionSeen?.text) lastActionSeen = { text: value, at: Date.now() };
  const left = value && lastActionSeen ? lastActionSeen.at + ms - Date.now() : 0;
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
  const copyText = useButtonText(BUTTON.copyUrl);
  const updateText = useButtonText(BUTTON.updatePlugin);

  const select = (appid: number | null) => {
    // Another game opens with its sections (Details, Advanced options) closed.
    if (appid !== lastSelected) closeSections("game-");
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

  useEffect(() => {
    if (overview) showSplash(overview.splash, overview.settings.reshade_gamepad);
  }, [overview]);

  const current = games?.find((g) => g.appid === selected) ?? null;
  // "Last action" only right after something happened; the full page keeps it.
  const recentAction = useRecent(deck.lastAction, LAST_ACTION_MS);
  const settings = overview?.settings;
  const pluginUpdate = overview?.plugin_update;
  const selfUpdate = useCanSelfUpdate(pluginUpdate);

  return (
    <>
      <Section title="Game">
        {games === null ? (
          <Progress label="Looking for games…" />
        ) : games.length === 0 ? (
          <Row>
            <Field
              label="No Windows games found"
              description="Games that run natively on Linux cannot use ReShade. Force Proton in their compatibility settings."
            />
          </Row>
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

      {(recentAction || pluginUpdate?.update_available) && (
        <Section title="HDRDeck">
          {recentAction && (
            <Row>
              <Field label="Last action" description={recentAction} />
            </Row>
          )}
          {pluginUpdate?.update_available && (
            <>
              <Row>
                <Field
                  label="HDRDeck update available"
                  description={
                    `Version ${pluginUpdate.latest} is out (you have ${pluginUpdate.current}).` +
                    (selfUpdate ? "" : " Install it in Decky's settings: Developer, Install Plugin from URL.")
                  }
                />
              </Row>
              <Row>
                {selfUpdate ? (
                  <ButtonItem layout="below" disabled={deck.locked} onClick={() => updatePlugin(pluginUpdate)}>
                    {updateText ?? "Update HDRDeck"}
                  </ButtonItem>
                ) : (
                  <ButtonItem layout="below" onClick={() => copyInstallUrl(pluginUpdate.install_url)}>
                    {copyText ?? "Copy install URL"}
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
