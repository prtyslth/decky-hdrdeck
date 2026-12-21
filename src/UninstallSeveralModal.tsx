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
  Focusable,
  ModalRoot,
  ToggleField,
} from "@decky/ui";
import { useState } from "react";
import { GameSummary } from "./backend";
import { GameIcon } from "./GameIcon";
import { plural } from "./store";

interface Props {
  games: GameSummary[];
  onDone: (appids: number[] | null) => void;
  closeModal?: () => void;
}

const what = (g: GameSummary) =>
  g.addon_installed ? `ReShade and the ${g.addon_kind === "luma" ? "Luma" : "RenoDX"} mod` : "ReShade";

/** The checklist for uninstalling HDRDeck from several games. Nothing is ticked at first. */
export function UninstallSeveralModal({ games, onDone, closeModal }: Props) {
  const [selected, setSelected] = useState(() => new Set<number>());
  const chosen = games.filter((g) => selected.has(g.appid));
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

  return (
    <ModalRoot onCancel={() => onDone(null)} closeModal={closeModal}>
      <DialogHeader>Uninstall from several games</DialogHeader>
      <DialogBody>
        <DialogBodyText>
          Removes what HDRDeck installed (ReShade and its mod) and puts back the files it moved aside. Other mods and your
          ReShade settings stay; use Reset all games to remove everything.
        </DialogBodyText>
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px", margin: "8px 0" }}>
          <DialogButton style={{ flex: 1 }} onClick={() => setSelected(new Set(games.map((g) => g.appid)))}>
            Select all
          </DialogButton>
          <DialogButton style={{ flex: 1 }} onClick={() => setSelected(new Set())}>
            Select none
          </DialogButton>
        </Focusable>
        <DialogControlsSection>
          <DialogControlsSectionHeader>{`Installed by HDRDeck (${games.length})`}</DialogControlsSectionHeader>
          {games.map((g) => (
            <ToggleField
              key={g.appid}
              label={g.name}
              icon={<GameIcon appid={g.appid} size={24} />}
              description={what(g)}
              checked={selected.has(g.appid)}
              onChange={(on) => toggle(g.appid, on)}
            />
          ))}
        </DialogControlsSection>
      </DialogBody>
      <DialogFooter>
        <DialogBodyText>{chosen.length ? `Will uninstall from ${plural(chosen.length, "game")}.` : "Tick at least one game."}</DialogBodyText>
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px" }}>
          <DialogButtonPrimary style={{ flex: 1 }} disabled={!chosen.length} onClick={() => finish(chosen.map((g) => g.appid))}>
            {`Uninstall from ${plural(chosen.length, "game")}`}
          </DialogButtonPrimary>
          <DialogButtonSecondary style={{ flex: 1 }} onClick={() => finish(null)}>
            Cancel
          </DialogButtonSecondary>
        </Focusable>
      </DialogFooter>
    </ModalRoot>
  );
}
