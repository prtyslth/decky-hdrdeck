// The full-screen page (Decky route), laid out like Steam's and Decky's settings.
import * as DFL from "@decky/ui";
import { Focusable, Navigation, SidebarNavigation } from "@decky/ui";
import { ReactNode, useLayoutEffect, useState } from "react";
import { FaCog, FaGamepad, FaPuzzlePiece, FaQuestionCircle, FaSyncAlt, FaUndo } from "react-icons/fa";
import { SurfaceContext } from "../layout";
import { PAGE_ROUTE, TITLE, outcomeSignal } from "../store";
import { useDeck } from "../useDeck";
import { pageState } from "./common";
import { CompatPage } from "./CompatPage";
import { GamesPage } from "./GamesPage";
import { HelpPage } from "./HelpPage";
import { ResetPage } from "./ResetPage";
import { SettingsPage } from "./SettingsPage";
import { UpdatesPage } from "./UpdatesPage";

type RouterHistory = { replace(path: string): void };

/** Steam's router history, or null if it cannot be found (it is internal to Steam and moves). */
function routerHistory(): RouterHistory | null {
  const has = (e: any) => typeof e?.m_history?.replace === "function";
  // Decky 4 finds only exported objects with findModuleExport; findVar (new there) looks at the rest.
  for (const find of [DFL.findModuleExport, (DFL as any).findVar]) {
    try {
      const history = find?.(has)?.m_history;
      if (history) return history;
    } catch {
      // try the next way
    }
  }
  return null;
}

const GAMES_ROUTE = `${PAGE_ROUTE}/games`;

/** Notes which page the sidebar shows: it only mounts the current one. */
function Shown({ id, children }: { id: string; children: ReactNode }) {
  useLayoutEffect(() => {
    pageState.shown = id;
  }, [id]);
  return <>{children}</>;
}

export function HdrDeckPage() {
  // A new visit starts at the game list.
  useState(() => {
    pageState.game = null;
    pageState.shown = "games";
    return null;
  });
  const deck = useDeck();
  // How the last visit's batch action went is old news; a failure stays until the next action.
  useLayoutEffect(() => {
    if (outcomeSignal.get()?.problem === false) outcomeSignal.set(null);
  }, []);
  // Steam's sidebar is route-driven: it shows the page whose route matches the current location
  // and switches with history.replace(route). Without routes nothing can be selected.
  const page = (identifier: string, title: string, icon: ReactNode, content: ReactNode) => ({
    identifier,
    route: `${PAGE_ROUTE}/${identifier}`,
    visible: true,
    title,
    icon,
    content: (
      <Shown key={identifier} id={identifier}>
        {content}
      </Shown>
    ),
  });
  const pages = [
    page("games", "Games", <FaGamepad />, <GamesPage deck={deck} />),
    page("updates", "Updates", <FaSyncAlt />, <UpdatesPage deck={deck} />),
    page("settings", "Settings", <FaCog />, <SettingsPage deck={deck} />),
    page("compat", "Other plugins", <FaPuzzlePiece />, <CompatPage deck={deck} />),
    page("reset", "Reset and backups", <FaUndo />, <ResetPage deck={deck} />),
    page("help", "Help", <FaQuestionCircle />, <HelpPage deck={deck} />),
  ];
  return (
    <SurfaceContext.Provider value="page">
      {/* B goes back one step, wherever the focus is (also in the sidebar): from a game to the
          list, from another category to the game list. Only B on the game list leaves HDRDeck. */}
      <Focusable
        style={{ height: "100%" }}
        onCancelButton={(evt) => {
          evt.stopPropagation();
          if (pageState.closeGame) {
            pageState.closeGame();
            return;
          }
          // Switch to the game list the way the sidebar does (replace), so B there leaves HDRDeck.
          // Without the history B leaves right away: Navigate would add a step and trap B in a loop.
          const history = pageState.shown === "games" ? null : routerHistory();
          if (history) history.replace(GAMES_ROUTE);
          // Steam does not always go back by itself from a plugin's page (the sidebar keeps B).
          else Navigation.NavigateBack();
        }}
      >
        <SidebarNavigation title={TITLE} showTitle pages={pages} />
      </Focusable>
    </SurfaceContext.Provider>
  );
}
