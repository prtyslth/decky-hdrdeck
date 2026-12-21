import { Field } from "@decky/ui";
import { Section } from "../layout";
import { Progress } from "../Progress";
import { Deck } from "../useDeck";

/** What the page remembers while it is open (switching categories re-creates them). */
export const pageState = {
  game: null as number | null,
  onlyWithMods: false,
  /** The game last opened from the list; focus goes back to it when the list returns. */
  lastGame: null as number | null,
  /** Set while a game is open: closes it, back to the list. B anywhere on the page uses it. */
  closeGame: null as (() => void) | null,
  /** The category the sidebar shows, e.g. "settings". */
  shown: "games",
};

/** Progress of a running action and the outcome of the last one, at the top of a page. */
export function StatusRows({ deck, page, lastAction = true }: { deck: Deck; page: string; lastAction?: boolean }) {
  const showLast = lastAction && !!deck.lastAction;
  // Only on the page whose action is running (an update's download is not shown under Reset).
  const label = deck.progressOrigin === null || deck.progressOrigin === page ? deck.progressLabel : null;
  if (!label && !showLast) return null;
  return (
    <Section>
      {label && <Progress label={label} fraction={deck.progressFraction} />}
      {showLast && <Field focusable label="Last action" description={deck.lastAction} />}
    </Section>
  );
}
