// A game's page in the full-screen view. It is a route of its own, like a game's page in
// Steam's library: Steam puts the focus on it when it opens, and B goes back to the list.
import { ButtonItem, DialogBody, Navigation, useParams } from "@decky/ui";
import { GameDetail } from "../GameDetail";
import { Section, SurfaceContext } from "../layout";
import { Progress } from "../Progress";
import { onGameChanged } from "../QuickAccess";
import { PAGE_ROUTE } from "../store";
import { useDeck } from "../useDeck";
import { StatusRows, pageState } from "./common";

/** Not under PAGE_ROUTE: that route is not exact, so it would show the sidebar page instead. */
export const GAME_ROUTE = `${PAGE_ROUTE}-game/:appid`;

export function openGamePage(appid: number) {
  pageState.lastGame = appid;
  Navigation.Navigate(`${PAGE_ROUTE}-game/${appid}`);
}

export function GameRoutePage() {
  const { appid: param } = useParams<{ appid: string }>();
  const appid = Number(param);
  const deck = useDeck();
  const { overview, games } = deck;
  const settings = overview?.settings;
  const known = games?.some((g) => g.appid === appid);
  return (
    <SurfaceContext.Provider value="page">
      {/* Below Steam's top bar, scrolling like Decky's own full-screen pages. */}
      <div style={{ marginTop: "40px", height: "calc(100% - 40px)", overflowY: "auto" }}>
        <DialogBody>
          <StatusRows deck={deck} lastAction={false} />
          {settings && overview && known ? (
            <>
              <GameDetail
                key={appid}
                appid={appid}
                settings={settings}
                downloadsDir={overview.downloads_dir}
                locked={deck.locked}
                setBusy={deck.setBusy}
                refresh={deck.version}
                onChanged={onGameChanged}
              />
              <Section>
                <ButtonItem layout="below" onClick={() => Navigation.NavigateBack()}>
                  Back to all games
                </ButtonItem>
              </Section>
            </>
          ) : (
            <Section>
              {games === null || !overview ? (
                <Progress label="Loading…" />
              ) : (
                <ButtonItem layout="below" description="This game is no longer installed." onClick={() => Navigation.NavigateBack()}>
                  Back to all games
                </ButtonItem>
              )}
            </Section>
          )}
        </DialogBody>
      </div>
    </SurfaceContext.Provider>
  );
}
