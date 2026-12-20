import { DialogBody, Field } from "@decky/ui";
import { useEffect, useState } from "react";
import { Compat, getCompat } from "../backend";
import { Section } from "../layout";
import { readLaunchOptions } from "../launchOptions";
import { Progress } from "../Progress";
import { Deck } from "../useDeck";

/** Plugins that change how a game starts, and what HDRDeck does about each. */
const PLUGINS: [string, string][] = [
  [
    "MAKO",
    "Hides HDR from games unless Enable HDR (Restart) is on for the game in MAKO. HDRDeck reads MAKO's settings and says when it is off.",
  ],
  [
    "Decky LSFG-VK",
    "Its Disable HDR and Disable Gamescope WSI workarounds turn HDR off for a game. HDRDeck says when either is on.",
  ],
  [
    "Decky Framegen",
    "Replaces ReShade's DLL every time the game starts. HDRDeck installs ReShade through its OptiScaler instead: start the game once, then install.",
  ],
  ["HelixSR and OptiScaler", "They load ReShade themselves, as ReShade64.dll, so both work in the same game."],
];

interface Checked {
  appid: number;
  name: string;
  compat: Compat | null;
}

/** Launch options of every game with HDRDeck, checked for plugins that hide HDR or replace ReShade. */
export function CompatPage({ deck }: { deck: Deck }) {
  const installed = (deck.games ?? []).filter((g) => g.installed);
  const key = installed.map((g) => g.appid).join(",");
  const [checked, setChecked] = useState<Checked[] | null>(null);

  useEffect(() => {
    if (deck.games === null) return;
    let cancelled = false;
    (async () => {
      const out: Checked[] = [];
      for (const g of installed) {
        const options = await readLaunchOptions(g.appid);
        let compat: Compat | null = null;
        try {
          compat = await getCompat(g.appid, options);
        } catch (e) {
          console.error("[HDRDeck] get_compat failed", e);
        }
        out.push({ appid: g.appid, name: g.name, compat });
      }
      if (!cancelled) setChecked(out);
    })();
    return () => {
      cancelled = true;
    };
  }, [key, deck.games === null, deck.version]);

  const withNotes = (checked ?? []).filter((c) => c.compat?.notes.length);
  const fine = (checked ?? []).filter((c) => c.compat && !c.compat.notes.length);

  return (
    <DialogBody>
      <Section title="Games with HDRDeck">
        {checked === null ? (
          <Progress label="Checking launch options…" />
        ) : installed.length === 0 ? (
          <Field focusable label="No games with HDRDeck yet" description="Games you install ReShade into are checked here." />
        ) : (
          <>
            {withNotes.map((c) => (
              <Field
                key={c.appid}
                focusable
                label={c.name}
                description={c.compat!.notes.map((n) => `${n.title}: ${n.text}`).join(" ")}
              />
            ))}
            {fine.length > 0 && (
              <Field
                focusable
                label={withNotes.length ? "No problems in the other games" : "No problems found"}
                description={fine.map((c) => c.name).join(", ")}
              />
            )}
          </>
        )}
      </Section>
      <Section title="What HDRDeck checks">
        {PLUGINS.map(([name, text]) => (
          <Field key={name} focusable label={name} description={text} />
        ))}
      </Section>
    </DialogBody>
  );
}
