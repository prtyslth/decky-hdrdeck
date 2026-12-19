import {
  DialogBody,
  DialogBodyText,
  DialogButton,
  DialogButtonPrimary,
  DialogButtonSecondary,
  DialogFooter,
  DialogHeader,
  ModalRoot,
  ToggleField,
} from "@decky/ui";
import { useState } from "react";

export interface ResetGame {
  appid: number;
  name: string;
  /** HDRDeck or another mod tool is installed. */
  modded: boolean;
}

export interface ResetChoice {
  appids: number[];
  /** Also clear launch options and the forced compatibility tool. */
  steamSettings: boolean;
}

interface Props {
  games: ResetGame[];
  onDone: (choice: ResetChoice | null) => void;
  closeModal?: () => void;
}

/** Lets the user pick which games "Reset all games" touches. Games with mods are preselected. */
export function ResetAllModal({ games, onDone, closeModal }: Props) {
  const [selected, setSelected] = useState(() => new Set(games.filter((g) => g.modded).map((g) => g.appid)));
  const [steamSettings, setSteamSettings] = useState(false);
  const finish = (choice: ResetChoice | null) => {
    onDone(choice);
    closeModal?.();
  };
  const toggle = (appid: number, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(appid);
    else next.delete(appid);
    setSelected(next);
  };
  // Without the Steam settings only games with mods have anything to reset.
  const listed = steamSettings ? games : games.filter((g) => g.modded);
  const chosen = listed.filter((g) => selected.has(g.appid));
  const plural = (n: number) => `${n} game${n === 1 ? "" : "s"}`;

  return (
    // ModalRoot closes itself on B / a click outside and then calls onCancel.
    <ModalRoot onCancel={() => onDone(null)} closeModal={closeModal}>
      <DialogHeader>Reset all games</DialogHeader>
      <DialogBody>
        <DialogBodyText>
          Removes ReShade, RenoDX and every other mod (OptiScaler, HelixSR, Luma, DXVK, dgVoodoo, Special K, ENB, ASI
          loaders) from the selected games. Settings made in those mods are lost. Removed files are moved to HDRDeck's
          data folder, and Steam verifies those games.
        </DialogBodyText>
        <ToggleField
          label="Also reset Steam settings"
          description="Clears the launch options and the forced compatibility tool (Proton version), so the games run with Steam's defaults. This cannot be undone."
          checked={steamSettings}
          onChange={setSteamSettings}
        />
        <DialogButton onClick={() => setSelected(new Set(listed.map((g) => g.appid)))}>Select all</DialogButton>
        <DialogButton onClick={() => setSelected(new Set())}>Select none</DialogButton>
        {listed.length === 0 && <DialogBodyText>No game has mods installed.</DialogBodyText>}
        {listed.map((g) => (
          <ToggleField
            key={g.appid}
            label={g.name}
            description={g.modded ? "Mods installed" : undefined}
            checked={selected.has(g.appid)}
            onChange={(on) => toggle(g.appid, on)}
          />
        ))}
      </DialogBody>
      <DialogFooter>
        <DialogButtonPrimary
          disabled={chosen.length === 0}
          onClick={() => finish({ appids: chosen.map((g) => g.appid), steamSettings })}
        >
          {`Reset ${plural(chosen.length)}`}
        </DialogButtonPrimary>
        <DialogButtonSecondary onClick={() => finish(null)}>Cancel</DialogButtonSecondary>
      </DialogFooter>
    </ModalRoot>
  );
}
