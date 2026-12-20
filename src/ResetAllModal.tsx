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
import { GameIcon } from "./GameIcon";
import { ResetOptions } from "./reset";

export interface ResetGame {
  appid: number;
  name: string;
  /** HDRDeck or another mod tool is installed. */
  modded: boolean;
}

export interface ResetChoice extends ResetOptions {
  appids: number[];
}

interface Props {
  games: ResetGame[];
  onDone: (choice: ResetChoice | null) => void;
  closeModal?: () => void;
}

/** Lets the user pick which games "Reset all games" touches. Games with mods are preselected. */
export function ResetAllModal({ games, onDone, closeModal }: Props) {
  const [selected, setSelected] = useState(() => new Set(games.filter((g) => g.modded).map((g) => g.appid)));
  const [opts, setOpts] = useState<ResetOptions>({ mods: true, launchOptions: false, proton: false });
  const set = (part: Partial<ResetOptions>) => setOpts({ ...opts, ...part });
  const steamSettings = opts.launchOptions || opts.proton;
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
  // Only removing mods: only games with mods have anything to reset.
  const listed = steamSettings ? games : games.filter((g) => g.modded);
  const chosen = listed.filter((g) => selected.has(g.appid));
  const plural = (n: number) => `${n} game${n === 1 ? "" : "s"}`;

  const what = [
    opts.mods && "remove mods",
    opts.launchOptions && "clear launch options",
    opts.proton && "reset the Proton version",
  ].filter(Boolean) as string[];
  const summary =
    what.length === 0
      ? "Turn on at least one thing to reset."
      : chosen.length === 0
        ? "Pick at least one game."
        : `Will ${what.join(", ").replace(/, ([^,]*)$/, " and $1")} for ${plural(chosen.length)}.`;

  return (
    // ModalRoot closes itself on B / a click outside and then calls onCancel.
    <ModalRoot onCancel={() => onDone(null)} closeModal={closeModal}>
      <DialogHeader>Reset all games</DialogHeader>
      <DialogBody>
        <DialogControlsSection>
          <DialogControlsSectionHeader>1. What to reset</DialogControlsSectionHeader>
          <ToggleField
            label="Remove mods"
            description="ReShade, RenoDX, Luma and other mod tools (OptiScaler, HelixSR, DXVK, Special K, ENB…). Files go to HDRDeck's backups, then Steam verifies the game. Settings made in the mods are lost."
            checked={opts.mods}
            onChange={(on) => set({ mods: on })}
          />
          <ToggleField
            label="Clear launch options"
            description="Empties the launch options. This cannot be undone."
            checked={opts.launchOptions}
            onChange={(on) => set({ launchOptions: on })}
          />
          <ToggleField
            label="Reset Proton versions"
            description="Removes forced compatibility tools, so the games run with Steam's default. Games with a Linux version switch back to it."
            checked={opts.proton}
            onChange={(on) => set({ proton: on })}
          />
        </DialogControlsSection>
        <DialogControlsSection>
          <DialogControlsSectionHeader>{`2. Games (${chosen.length} of ${listed.length} selected)`}</DialogControlsSectionHeader>
          {listed.length === 0 ? (
            <DialogBodyText>
              No game has mods installed. Turn on Clear launch options or Reset Proton versions to pick from every game.
            </DialogBodyText>
          ) : (
            <>
              {!steamSettings && (
                <DialogBodyText>Only games with mods are listed. The Steam settings above list every game.</DialogBodyText>
              )}
              {/* Side by side with a gap, like the buttons at the bottom. */}
              <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px", margin: "8px 0" }}>
                <DialogButton style={{ flex: 1 }} onClick={() => setSelected(new Set(listed.map((g) => g.appid)))}>
                  Select all
                </DialogButton>
                <DialogButton style={{ flex: 1 }} onClick={() => setSelected(new Set())}>
                  Select none
                </DialogButton>
              </Focusable>
              {listed.map((g) => (
                <ToggleField
                  key={g.appid}
                  label={g.name}
                  icon={<GameIcon appid={g.appid} size={24} />}
                  description={g.modded ? "Mods installed" : "No mods"}
                  checked={selected.has(g.appid)}
                  onChange={(on) => toggle(g.appid, on)}
                />
              ))}
            </>
          )}
        </DialogControlsSection>
      </DialogBody>
      <DialogFooter>
        <DialogBodyText>{summary}</DialogBodyText>
        {/* Side by side with a gap, like Steam's own two-button dialogs. */}
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px" }}>
          <DialogButtonPrimary
            style={{ flex: 1 }}
            disabled={chosen.length === 0 || what.length === 0}
            onClick={() => finish({ appids: chosen.map((g) => g.appid), ...opts })}
          >
            {`Reset ${plural(chosen.length)}`}
          </DialogButtonPrimary>
          <DialogButtonSecondary style={{ flex: 1 }} onClick={() => finish(null)}>Cancel</DialogButtonSecondary>
        </Focusable>
      </DialogFooter>
    </ModalRoot>
  );
}
