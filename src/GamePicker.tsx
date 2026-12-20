import { ButtonItem, DialogBody, DialogControlsSection, DialogControlsSectionHeader, DialogHeader, Field, ModalRoot, showModal } from "@decky/ui";
import { FaChevronRight } from "react-icons/fa";
import { GameSummary } from "./backend";
import { GameIcon, gameLabel } from "./GameIcon";
import { gameStatus, groupGames } from "./store";

/**
 * The panel's game choice: a button that opens the list of games in a dialog.
 *
 * This replaced a dropdown. Picking a game with A closed Steam's menu and the same press opened it
 * again, which the dropdown could not reliably stop. Here the button is ours, so it simply ignores
 * a press that comes right after a pick.
 */
let lastPick = 0;
const REOPEN_GUARD_MS = 600;

interface PickerProps {
  games: GameSummary[];
  selected: number | null;
  onPick: (appid: number) => void;
  closeModal?: () => void;
}

function GamePickerModal({ games, selected, onPick, closeModal }: PickerProps) {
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
      <DialogHeader>Select a game</DialogHeader>
      <DialogBody>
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

export function GamePicker({ games, selected, onPick, label }: Omit<PickerProps, "closeModal"> & { label: string }) {
  const current = games.find((g) => g.appid === selected);
  return (
    <ButtonItem
      layout="below"
      label={label}
      onClick={() => {
        if (Date.now() - lastPick < REOPEN_GUARD_MS) return;
        showModal(<GamePickerModal games={games} selected={selected} onPick={onPick} />);
      }}
    >
      {current ? gameLabel(current.appid, current.name) : "Select a game"}
    </ButtonItem>
  );
}
