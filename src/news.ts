// Mod news: games that got a mod, mod updates and installs a game update broke. Checked in the
// background for as long as the plugin is loaded, so it is not tied to an open page.
import { Navigation } from "@decky/ui";
import { toaster } from "@decky/api";
import { NewsItems, checkNews, clearNewMods } from "./backend";
import { PAGE_ROUTE, TITLE, newsSignal, plural } from "./store";

/** After Steam's start, when the network is usually up. */
const FIRST_CHECK_MS = 60_000;
const CHECK_EVERY_MS = 6 * 3600_000;

/** One line for the toast, the most urgent first; null when there is nothing new. */
export function newsText({ broken, mod_updates, new_mods }: NewsItems): string | null {
  const count = (items: { name: string }[], one: string, many: string) =>
    items.length === 0 ? null : items.length === 1 ? `${items[0].name}: ${one}` : `${plural(items.length, "game")}: ${many}`;
  const parts = [
    count(broken, "needs repair", "need repair"),
    count(mod_updates, "mod update", "mod updates"),
    count(new_mods, "new HDR mod", "new HDR mods"),
  ].filter(Boolean);
  return parts.length ? parts.join(". ") : null;
}

async function check(announce: boolean, force: boolean) {
  try {
    const news = await checkNews(announce, force);
    if (news.busy) return;
    newsSignal.set(news);
    const text = newsText(news.announce);
    if (text) {
      toaster.toast({ title: TITLE, body: text, onClick: () => Navigation.Navigate(`${PAGE_ROUTE}/updates`) });
    }
  } catch (e) {
    console.error("[HDRDeck] check_news failed", e);
  }
}

/** Re-reads the lists for the Updates page. `force` asks the servers for mod updates now. */
export const loadNews = (force = false) => check(false, force);

export async function clearNews() {
  await clearNewMods();
  await loadNews();
}

/** Starts the background checks; returns what stops them. */
export function watchNews(): () => void {
  const first = setTimeout(() => check(true, false), FIRST_CHECK_MS);
  const timer = setInterval(() => check(true, false), CHECK_EVERY_MS);
  return () => {
    clearTimeout(first);
    clearInterval(timer);
  };
}
