// The full-screen page (Decky route), laid out like Steam's and Decky's settings.
import { Focusable, Navigation, SidebarNavigation, findModuleExport } from "@decky/ui";
import { ReactNode, useState } from "react";
import { FaCog, FaGamepad, FaPuzzlePiece, FaQuestionCircle, FaSyncAlt, FaUndo } from "react-icons/fa";
import { SurfaceContext } from "../layout";
import { PAGE_ROUTE, TITLE } from "../store";
import { useDeck } from "../useDeck";
import { pageState } from "./common";
import { CompatPage } from "./CompatPage";
import { GamesPage } from "./GamesPage";
import { HelpPage } from "./HelpPage";
import { ResetPage } from "./ResetPage";
import { SettingsPage } from "./SettingsPage";
import { UpdatesPage } from "./UpdatesPage";

/** Steam's router history (the one Decky itself uses), or null if it cannot be found. */
function routerHistory(): { location?: { pathname?: string }; replace(path: string): void } | null {
  try {
    const history = findModuleExport((e: any) => e?.m_history)?.m_history;
    return history && typeof history.replace === "function" ? history : null;
  } catch {
    return null;
  }
}

const GAMES_ROUTE = `${PAGE_ROUTE}/games`;

function onGamesPage(): boolean {
  const path = routerHistory()?.location?.pathname;
  // The bare route shows the first page, Games.
  return !path || path === PAGE_ROUTE || path === `${PAGE_ROUTE}/` || path.startsWith(GAMES_ROUTE);
}

/** Switches to the game list the way the sidebar does, so B there still leaves HDRDeck. */
function toGamesPage() {
  const history = routerHistory();
  if (history) history.replace(GAMES_ROUTE);
  else Navigation.Navigate(GAMES_ROUTE);
}

export function HdrDeckPage() {
  // A new visit starts at the game list.
  useState(() => {
    pageState.game = null;
    return null;
  });
  const deck = useDeck();
  // Steam's sidebar is route-driven: it shows the page whose route matches the current location
  // and switches with history.replace(route). Without routes nothing can be selected.
  const page = (identifier: string, title: string, icon: ReactNode, content: ReactNode) => ({
    identifier,
    route: `${PAGE_ROUTE}/${identifier}`,
    visible: true,
    title,
    icon,
    content,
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
          if (pageState.closeGame) {
            evt.stopPropagation();
            pageState.closeGame();
          } else if (!onGamesPage()) {
            evt.stopPropagation();
            toGamesPage();
          } else {
            // Steam does not always go back by itself from a plugin's page (the sidebar keeps B).
            evt.stopPropagation();
            Navigation.NavigateBack();
          }
        }}
      >
        <SidebarNavigation title={TITLE} showTitle pages={pages} />
      </Focusable>
    </SurfaceContext.Provider>
  );
}
