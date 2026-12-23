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

/** Progress of a page's running action, and how its last one ended, at the top of the page. */
export function StatusRows({ deck, page, outcome: show = true }: { deck: Deck; page: string; outcome?: boolean }) {
  const outcome = show && deck.outcome && (deck.outcome.page === null || deck.outcome.page === page) ? deck.outcome : null;
  // Only on the page whose action is running (an update's download is not shown under Reset).
  const label = deck.progressOrigin === null || deck.progressOrigin === page ? deck.progressLabel : null;
  if (!label && !outcome) return null;
  return (
    <Section>
      {label && <Progress label={label} fraction={deck.progressFraction} />}
      {outcome && <Field focusable label={outcome.title} description={outcome.text} />}
    </Section>
  );
}
