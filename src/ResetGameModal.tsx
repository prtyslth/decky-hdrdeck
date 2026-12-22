import {
  DialogBody,
  DialogBodyText,
  DialogButtonPrimary,
  DialogButtonSecondary,
  DialogFooter,
  DialogHeader,
  Focusable,
  ModalRoot,
  ToggleField,
} from "@decky/ui";
import { useState } from "react";
import { ResetOptions } from "./reset";

interface Props {
  name: string;
  /** The mods that would be removed, e.g. "ReShade, RenoDX"; empty if none were found. */
  mods: string;
  /** The game's launch options right now; null if Steam did not answer. */
  launchOptions: string | null;
  /** Other plugins' launchers in the launch options, e.g. "MAKO"; clearing them turns those plugins off for the game. */
  launchers?: string[];
  /** A non-Steam game: Steam cannot verify its files, and it may need its forced Proton to start at all. */
  shortcut?: boolean;
  onDone: (choice: ResetOptions | null) => void;
  closeModal?: () => void;
}

/** "Reset game": pick what to put back to default. Only removing mods is preselected. */
export function ResetGameModal({ name, mods, launchOptions, launchers = [], shortcut = false, onDone, closeModal }: Props) {
  const [choice, setChoice] = useState<ResetOptions>({ mods: !!mods, launchOptions: false, proton: false });
  const set = (part: Partial<ResetOptions>) => setChoice({ ...choice, ...part });
  const finish = (result: ResetOptions | null) => {
    onDone(result);
    closeModal?.();
  };
  const launchText =
    launchOptions === null ? "Could not read them." : launchOptions.trim() ? `Now: ${launchOptions}` : "Already empty.";
  const launcherText = launchers.length ? ` This also turns ${launchers.join(" and ")} off for this game.` : "";

  return (
    // ModalRoot closes itself on B / a click outside and then calls onCancel.
    <ModalRoot onCancel={() => onDone(null)} closeModal={closeModal}>
      <DialogHeader>{`Reset ${name}`}</DialogHeader>
      <DialogBody>
        <DialogBodyText>Choose what to put back to default.</DialogBodyText>
        <ToggleField
          label="Remove mods"
          description={
            mods
              ? `${mods}. Files are moved to HDRDeck's data folder` +
                (shortcut ? "; Steam cannot verify a non-Steam game. " : ", then Steam verifies the game files. ") +
                "Settings made in those mods are lost."
              : "No mods found in this game."
          }
          disabled={!mods}
          checked={choice.mods}
          onChange={(on) => set({ mods: on })}
        />
        <ToggleField
          label="Clear launch options"
          description={`Empties the game's launch options.${launcherText} ${launchText}`}
          checked={choice.launchOptions}
          onChange={(on) => set({ launchOptions: on })}
        />
        {!shortcut && <ToggleField
          label="Reset Proton version"
          description="Removes a forced compatibility tool, so the game runs with Steam's default. A game with a Linux version switches back to it, which downloads different game files."
          checked={choice.proton}
          onChange={(on) => set({ proton: on })}
        />}
      </DialogBody>
      <DialogFooter>
        {/* Side by side with a gap, like Steam's own two-button dialogs. */}
        <Focusable flow-children="horizontal" style={{ display: "flex", gap: "12px" }}>
          <DialogButtonPrimary
            style={{ flex: 1 }}
            disabled={!choice.mods && !choice.launchOptions && !choice.proton}
            onClick={() => finish(choice)}
          >
            Reset
          </DialogButtonPrimary>
          <DialogButtonSecondary style={{ flex: 1 }} onClick={() => finish(null)}>Cancel</DialogButtonSecondary>
        </Focusable>
      </DialogFooter>
    </ModalRoot>
  );
}
