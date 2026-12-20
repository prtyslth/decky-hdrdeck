// The full-screen page (Decky route), laid out like Steam's and Decky's settings.
import { Focusable, Navigation, SidebarNavigation } from "@decky/ui";
import { ReactNode, useRef, useState } from "react";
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

export function HdrDeckPage() {
  // A new visit starts at the game list.
  useState(() => {
    pageState.game = null;
    return null;
  });
  const deck = useDeck();
  const navigateTo = useRef<((identifier: string) => void) | null>(null);
  const toGames = () => {
    if (navigateTo.current) navigateTo.current("games");
    else Navigation.Navigate(`${PAGE_ROUTE}/games`);
  };
  // Every page has its own route under the page's route, as on Decky's settings page.
  // B goes back one step: from any other page to the game list (the game list itself
  // handles B in a game), and only B on the game list leaves HDRDeck.
  const page = (identifier: string, title: string, icon: ReactNode, content: ReactNode) => ({
    identifier,
    route: `${PAGE_ROUTE}/${identifier}`,
    title,
    icon,
    content:
      identifier === "games" ? (
        content
      ) : (
        <Focusable
          onCancelButton={(evt) => {
            evt.stopPropagation();
            toGames();
          }}
          onCancelActionDescription="All games"
        >
          {content}
        </Focusable>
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
      {/* B with a game open goes back to the list, also when the focus is in the sidebar. */}
      <Focusable
        style={{ height: "100%" }}
        onCancelButton={(evt) => {
          if (!pageState.closeGame) return;
          evt.stopPropagation();
          pageState.closeGame();
        }}
      >
        <SidebarNavigation
          title={TITLE}
          showTitle
          pages={pages}
          // Steam's own prop (not in @decky/ui's types): hands out a function that switches pages.
          {...({
            fnSetNavigateToPage: (fn: unknown) => {
              if (typeof fn === "function") navigateTo.current = fn as (identifier: string) => void;
            },
          } as object)}
        />
      </Focusable>
    </SurfaceContext.Provider>
  );
}
