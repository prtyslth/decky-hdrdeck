import {
  DialogBody,
  DialogBodyText,
  DialogButton,
  DialogButtonPrimary,
  DialogButtonSecondary,
  DialogControlsSection,
  DialogControlsSectionHeader,
  DialogFooter,
  DialogHeader,
  Field,
  Focusable,
  ModalRoot,
  ToggleField,
} from "@decky/ui";
import { useState } from "react";
import { GameSummary } from "./backend";
import { GameIcon } from "./GameIcon";
import { isShortcut, plural } from "./store";

/** Why a game is not ticked from the start, or null when it is safe to install as is. */
export function bulkCaution(g: GameSummary): string | null {
  if (g.anticheat.length) return `Anti-cheat (${g.anticheat.join(", ")}): mods can get the account banned online`;
  const moves = g.will_move ?? [];
  if (moves.length) return `Moves ${moves.join(", ")} of another install to a backup (put back on uninstall)`;
  if (isShortcut(g.appid)) return "Non-Steam game: anti-cheat can only be looked up by name, and the mod is matched by name too";
  if (g.caution) return g.caution;
  if (g.mod_kind === "generic") return "Generic mod for its engine: check the notes and the game's settings";
  return null;
}

const modWord = (g: GameSummary) => (g.mod_kind === "luma" ? "Luma" : "RenoDX");

/** Short notes for a row: what loads ReShade, then the game page's notes. */
export function bulkNotes(g: GameSummary): string[] {
  const notes = g.loader ? [`Installed next to ${g.loader}, which loads ReShade; it stays as it is`] : [];
  return [...notes, ...(g.notes ?? []).map((n) => shorten(n))];
}

function shorten(text: string, max = 220): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > max ? flat.slice(0, max - 1).trimEnd() + "…" : flat;
}

/** Games one press can install: a downloadable mod, nothing installed by HDRDeck yet. */
export function bulkCandidates(games: GameSummary[]): GameSummary[] {
  return games.filter((g) => !g.installed && g.mod_downloadable && g.mod_kind !== "none" && g.can_install);
}

/** Games with a mod that has to be downloaded by hand (e.g. from Nexus): left out, with the reason. */
export function bulkManual(games: GameSummary[]): GameSummary[] {
  return games.filter((g) => !g.installed && g.has_exe && !g.mod_downloadable && g.mod_kind !== "none");
}

interface Props {
  games: GameSummary[];
  /** Shown apart: their mod needs a manual download. */
  manual?: GameSummary[];
  onDone: (appids: number[] | null) => void;
  closeModal?: () => void;
}

/**
 * The checklist for installing on several games. Only games with their own mod and nothing that
 * could go wrong are ticked; games with anti-cheat are listed apart, with the ban risk in front.
 */
export function BulkInstallModal({ games, manual = [], onDone, closeModal }: Props) {
  const safe = games.filter((g) => !bulkCaution(g));
  const careful = games.filter((g) => bulkCaution(g) && !g.anticheat.length);
  const anticheat = games.filter((g) => g.anticheat.length);
  const [selected, setSelected] = useState(() => new Set(safe.map((g) => g.appid)));
  const chosen = games.filter((g) => selected.has(g.appid));
  const chosenAnticheat = chosen.filter((g) => g.anticheat.length);
  const finish = (appids: number[] | null) => {
    onDone(appids);
    closeModal?.();
  };
  const toggle = (appid: number, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(appid);
    else next.delete(appid);
    setSelected(next);
  };
  const row = (g: GameSummary) => (
    <ToggleField
      key={g.appid}
      label={g.name}
      icon={<GameIcon appid={g.appid} size={24} />}
      description={
        <>
          {[`${modWord(g)} mod: ${g.mod_title ?? "?"}`, bulkCaution(g)].filter(Boolean).join(". ")}
          {bulkNotes(g).map((n, i) => (
            <div key={i} style={{ marginTop: "4px" }}>{`Note: ${n}`}</div>
          ))}
        </>
      }
      checked={selected.has(g.appid)}
      onChange={(on) => toggle(g.appid, on)}
    />
  );
  const group = (title: string, list: GameSummary[], text?: string) =>
    list.length > 0 && (
      <DialogControlsSection>
        <DialogControlsSectionHeader>{`${title} (${list.length})`}</DialogControlsSectionHeader>
        {text && <DialogBodyText>{text}</DialogBodyText>}
        {list.map(row)}
      </DialogControlsSection>
    );

  return (
    // ModalRoot closes itself on B / a click outside and then calls onCancel.
    <ModalRoot onCancel={() => onDone(null)} closeModal={closeModal}>
      <DialogHeader>Install HDR mods</DialogHeader>
      <DialogBody>
        <DialogBodyText>
          Installs ReShade and the matched mod in each ticked game, one after the other. Turn on HDR in each game afterwards as its
          page says. Every game can be undone with Uninstall or Reset game.
        </DialogBodyText>
        {games.length === 0 && manual.length === 0 ? (
          <DialogBodyText>No game without HDRDeck has a mod that can be downloaded.</DialogBodyText>
        ) : (
          <>
            {/* Side by side with a gap, like the buttons at the bottom. */}
            <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px", margin: "8px 0" }}>
              <DialogButton style={{ flex: 1 }} onClick={() => setSelected(new Set(safe.map((g) => g.appid)))}>
                Only the safe ones
              </DialogButton>
              <DialogButton style={{ flex: 1 }} onClick={() => setSelected(new Set())}>
                Select none
              </DialogButton>
            </Focusable>
            {group("Ready to install", safe, safe.length ? undefined : "No game is without a caution.")}
            {group("Check first", careful, "Not ticked: read the note under each game before ticking it.")}
            {group(
              "Anti-cheat: ban risk",
              anticheat,
              "These games use anti-cheat. ReShade with add-ons can be blocked or get the account banned in online modes. Only tick them if you play offline or single-player.",
            )}
            {manual.length > 0 && (
              <DialogControlsSection>
                <DialogControlsSectionHeader>{`Manual download, not included (${manual.length})`}</DialogControlsSectionHeader>
                <DialogBodyText>
                  The mod for these games is only offered on its own page. Download it there, then pick the file on the game's page.
                </DialogBodyText>
                {manual.map((g) => (
                  <Field
                    key={g.appid}
                    focusable
                    label={g.name}
                    icon={<GameIcon appid={g.appid} size={24} />}
                    description={[
                      `${modWord(g)} mod: ${g.mod_title ?? "?"}${g.mod_page ? ` (${g.mod_page})` : ""}`,
                      ...bulkNotes(g),
                    ].join(". ")}
                  />
                ))}
              </DialogControlsSection>
            )}
          </>
        )}
      </DialogBody>
      <DialogFooter>
        <DialogBodyText>
          {chosen.length === 0
            ? "Tick at least one game."
            : `Will install in ${plural(chosen.length, "game")}.` +
              (chosenAnticheat.length
                ? ` ${chosenAnticheat.length} of them ${chosenAnticheat.length === 1 ? "has" : "have"} anti-cheat.`
                : "")}
        </DialogBodyText>
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px" }}>
          <DialogButtonPrimary style={{ flex: 1 }} disabled={chosen.length === 0} onClick={() => finish(chosen.map((g) => g.appid))}>
            {`Install in ${plural(chosen.length, "game")}`}
          </DialogButtonPrimary>
          <DialogButtonSecondary style={{ flex: 1 }} onClick={() => finish(null)}>
            Cancel
          </DialogButtonSecondary>
        </Focusable>
      </DialogFooter>
    </ModalRoot>
  );
}
