// The full-screen page (Decky route), laid out like Steam's and Decky's settings.
import { SidebarNavigation } from "@decky/ui";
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

export function HdrDeckPage() {
  // A new visit starts at the game list.
  useState(() => {
    pageState.game = null;
    return null;
  });
  const deck = useDeck();
  // Every page has its own route under the page's route, as on Decky's settings page.
  const page = (identifier: string, title: string, icon: ReactNode, content: ReactNode) => ({
    identifier,
    route: `${PAGE_ROUTE}/${identifier}`,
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
      <SidebarNavigation title={TITLE} showTitle pages={pages} />
    </SurfaceContext.Provider>
  );
}
