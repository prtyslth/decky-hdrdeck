// The Quick Access panel: the current game, and a way to the full-screen page.
import { ButtonItem, DropdownOption, Field, Navigation, ToggleField } from "@decky/ui";
import { Dropdown } from "./Dropdown";
import { gameLabel } from "./GameIcon";
import { useEffect, useMemo, useState } from "react";
import { BUTTON, copyInstallUrl } from "./actions";
import { GameSummary } from "./backend";
import { GameDetail } from "./GameDetail";
import { Row, Section } from "./layout";
import { Progress } from "./Progress";
import { PAGE_ROUTE, bumpData, groupGames, hasMod, runningAppId, useButtonText } from "./store";
import { loadGames, loadOverview, useDeck } from "./useDeck";

// The panel is re-mounted every time it opens; remember what the user picked.
let lastSelected: number | null = null;
let lastAutoSelected: number | null = null;
let onlyWithMods = false;

/** Steam-style grouped game list for the dropdown. */
function gameOptions(games: GameSummary[]): DropdownOption[] {
  const option = (g: GameSummary) => ({ data: g.appid, label: gameLabel(g.appid, g.name) });
  const groups = groupGames(games);
  if (groups.length === 1) return groups[0][1].map(option);
  return groups.map(([label, list]) => ({ label, options: list.map(option) }));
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
  const [filterMods, setFilterMods] = useState(onlyWithMods);
  const copyText = useButtonText(BUTTON.copyUrl);

  const select = (appid: number | null) => {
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

  const visible = useMemo(() => (games ?? []).filter((g) => !filterMods || hasMod(g)), [games, filterMods]);
  const settings = overview?.settings;
  const pluginUpdate = overview?.plugin_update;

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
            <Row>
              <Dropdown
                layout="below"
                label={`${visible.length} game${visible.length === 1 ? "" : "s"}`}
                menuLabel="Select a game"
                strDefaultLabel="Select a game"
                rgOptions={gameOptions(visible)}
                selectedOption={selected}
                onChange={(o) => select(o.data)}
              />
            </Row>
            <Row>
              <ToggleField
                label="Only games with an HDR mod"
                description="Games with mods installed stay in the list"
                checked={filterMods}
                onChange={(v) => {
                  onlyWithMods = v;
                  setFilterMods(v);
                }}
              />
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

      <Section title="HDRDeck">
        {deck.lastAction && (
          <Row>
            <Field label="Last action" description={deck.lastAction} />
          </Row>
        )}
        {pluginUpdate?.update_available && (
          <>
            <Row>
              <Field
                label="HDRDeck update available"
                description={`Version ${pluginUpdate.latest} is out (you have ${pluginUpdate.current}). Install it in Decky's settings: Developer, Install Plugin from URL.`}
              />
            </Row>
            <Row>
              <ButtonItem layout="below" onClick={() => copyInstallUrl(pluginUpdate.install_url)}>
                {copyText ?? "Copy install URL"}
              </ButtonItem>
            </Row>
          </>
        )}
        <Row>
          <ButtonItem layout="below" description="Every game, updates, settings, reset and help" onClick={openPage}>
            All games and settings
          </ButtonItem>
        </Row>
      </Section>
    </>
  );
}
