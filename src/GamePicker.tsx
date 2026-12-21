import {
  ButtonItem,
  DialogBody,
  DialogControlsSection,
  DialogControlsSectionHeader,
  DialogHeader,
  Field,
  ModalRoot,
  ToggleField,
  showModal,
} from "@decky/ui";
import { useState } from "react";
import { FaChevronRight } from "react-icons/fa";
import { GameSummary } from "./backend";
import { GameIcon } from "./GameIcon";
import { gameStatus, groupGames, hasMod } from "./store";

/**
 * The panel's game choice: a button that opens the list of games in a dialog.
 *
 * This replaced a dropdown. Picking a game with A closed Steam's menu and the same press opened it
 * again, which the dropdown could not reliably stop. Here the button is ours, so it simply ignores
 * a press that comes right after a pick.
 */
let lastPick = 0;
/** The list's "Only games with an HDR mod" switch, kept while the plugin runs. */
let onlyWithMods = false;
const REOPEN_GUARD_MS = 600;

interface PickerProps {
  games: GameSummary[];
  selected: number | null;
  onPick: (appid: number) => void;
  closeModal?: () => void;
}

function GamePickerModal({ games: all, selected, onPick, closeModal }: PickerProps) {
  const [filterMods, setFilterMods] = useState(onlyWithMods);
  // The picked game stays in the list, even when the filter would hide it.
  const games = all.filter((g) => !filterMods || hasMod(g) || g.appid === selected);
  const pick = (appid: number) => {
    lastPick = Date.now();
    closeModal?.();
    onPick(appid);
  };
  const row = (g: GameSummary) => (
    <Field
      key={g.appid}
      label={g.name}
      icon={<GameIcon appid={g.appid} size={32} />}
      description={gameStatus(g)}
      focusable
      highlightOnFocus
      preferredFocus={g.appid === selected}
      onActivate={() => pick(g.appid)}
      childrenContainerWidth="min"
    >
      <FaChevronRight />
    </Field>
  );
  const groups = groupGames(games);
  return (
    // ModalRoot closes itself on B, and B goes no further.
    <ModalRoot closeModal={closeModal}>
      <DialogHeader>{`Select a game (${games.length})`}</DialogHeader>
      <DialogBody>
        <ToggleField
          label="Only games with an HDR mod"
          description="Games with mods installed stay in the list"
          checked={filterMods}
          onChange={(v) => {
            onlyWithMods = v;
            setFilterMods(v);
          }}
        />
        {groups.length === 1
          ? groups[0][1].map(row)
          : groups.map(([label, list]) => (
              <DialogControlsSection key={label}>
                <DialogControlsSectionHeader>{`${label} (${list.length})`}</DialogControlsSectionHeader>
                {list.map(row)}
              </DialogControlsSection>
            ))}
      </DialogBody>
    </ModalRoot>
  );
}

export function GamePicker({ games, selected, onPick }: Omit<PickerProps, "closeModal">) {
  const current = games.find((g) => g.appid === selected);
  return (
    <ButtonItem
      layout="below"
      onClick={() => {
        if (Date.now() - lastPick < REOPEN_GUARD_MS) return;
        showModal(<GamePickerModal games={games} selected={selected} onPick={onPick} />);
      }}
    >
      {current ? "Change game" : "Select a game"}
    </ButtonItem>
  );
}
