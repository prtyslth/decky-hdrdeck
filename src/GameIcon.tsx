import { gamepadDialogClasses, gamepadTabbedPageClasses } from "@decky/ui";
import { ReactNode } from "react";
import { GameSummary } from "./backend";
import { modStatus } from "./store";

/** The game's icon as Steam shows it in the library, or null if Steam has none. */
export function gameIconUrl(appid: number): string | null {
  try {
    const store = (window as any).appStore;
    const overview = store?.GetAppOverviewByAppID?.(appid);
    return (overview && store.GetIconURLForApp?.(overview)) || null;
  } catch {
    return null;
  }
}

export function GameIcon({ appid, size = 24 }: { appid: number; size?: number }) {
  const url = gameIconUrl(appid);
  if (!url) return null;
  return <img src={url} alt="" width={size} height={size} style={{ borderRadius: "2px", flexShrink: 0, objectFit: "cover" }} />;
}

/**
 * A game's name with its status right below, next to a large icon. Steam puts a Field's own
 * description under the icon, so this is the label, with Steam's style for descriptions.
 */
export function GameTitle({ name, status }: { name: string; status: ReactNode }) {
  const steamStyle = gamepadDialogClasses?.FieldDescription;
  return (
    <div>
      <div>{name}</div>
      <div className={steamStyle} style={steamStyle ? undefined : { fontSize: "12px", opacity: 0.7 }}>
        {status}
      </div>
    </div>
  );
}

/**
 * A game's installed mods as labels, then the rest of its status as text. The shape is that of the
 * badges on Steam's library tabs, the background that of the selected tab: the badges' own blue
 * stands out too much here. Without Steam's style the mods are listed as text.
 */
export function ModStatus({ game, warnAnticheat }: { game: GameSummary; warnAnticheat?: boolean }) {
  const { mods, text } = modStatus(game);
  const shape = gamepadTabbedPageClasses?.TabBadge;
  // In every list, so nobody installs into such a game without seeing it.
  const warning = warnAnticheat && game.anticheat?.length ? "Anti-cheat, ban risk online. " : "";
  if (!mods.length || !shape) return <>{warning + [mods.join(", "), text].filter(Boolean).join(". ")}</>;
  return (
    <>
      {warning && <div>{warning}</div>}
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "4px", marginTop: "2px" }}>
        {mods.map((mod) => (
          <span key={mod} className={shape} style={{ whiteSpace: "nowrap", background: "#ffffff26", color: "#dcdedf" }}>
            {mod}
          </span>
        ))}
        {text && <span>{text}</span>}
      </div>
    </>
  );
}

/** A game's name with its icon in front, for lists and dropdowns. */
export function gameLabel(appid: number, name: string, size = 20): ReactNode {
  if (!gameIconUrl(appid)) return name;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: "8px", minWidth: 0 }}>
      <GameIcon appid={appid} size={size} />
      <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{name}</span>
    </span>
  );
}
