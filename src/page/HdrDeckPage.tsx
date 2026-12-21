// The full-screen page (Decky route), laid out like Steam's and Decky's settings.
import { Focusable, SidebarNavigation } from "@decky/ui";
import { ReactNode, useState } from "react";
import { FaCog, FaGamepad, FaPuzzlePiece, FaQuestionCircle, FaSyncAlt, FaUndo } from "react-icons/fa";
import { SurfaceContext } from "../layout";
import { TITLE } from "../store";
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
  // The shown category is ours (Steam's controlled mode), so B can switch to the game list.
  const [current, setCurrent] = useState("games");
  const page = (identifier: string, title: string, icon: ReactNode, content: ReactNode) => ({ identifier, title, icon, content });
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
          } else if (current !== "games") {
            evt.stopPropagation();
            setCurrent("games");
          }
        }}
      >
        <SidebarNavigation title={TITLE} showTitle pages={pages} page={current} onPageRequested={setCurrent} />
      </Focusable>
    </SurfaceContext.Provider>
  );
}
