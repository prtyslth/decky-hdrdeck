// A game whose Linux version is installed: ReShade and the mods only work in the Windows one.
import { ButtonItem, Field } from "@decky/ui";
import { useEffect, useRef, useState } from "react";
import { PRIMARY_CLASS, Row } from "./layout";
import { ProtonTool, currentTool, forceProton, isProton, protonCandidates } from "./proton";
import { closedByPress, isSamePress, lastActionSignal, onButton, useButtonText } from "./store";

interface Props {
  appid: number;
  name: string;
  locked: boolean;
  /** Reads the game again, with a rescan. */
  onCheck: () => Promise<void>;
  confirm: (title: string, description: string, ok: string) => Promise<boolean>;
}

const BY_HAND = "In Steam, open the game's Properties, Compatibility, and force the use of a Proton version there.";

export function NeedsProton({ appid, name, locked, onCheck, confirm }: Props) {
  // The Proton Steam uses for the game already; its Windows files are still missing then.
  const [proton, setProton] = useState<ProtonTool | null>(null);
  /** What went wrong with the last switch. */
  const [problem, setProblem] = useState<string | null>(null);
  const alive = useRef(true);
  const busy = useRef(false);
  const id = `use-proton-${appid}`;
  const text = useButtonText(id);

  useEffect(() => {
    alive.current = true;
    currentTool(appid).then((tool) => alive.current && isProton(tool) && setProton(tool));
    return () => {
      alive.current = false;
    };
  }, [appid]);

  const switchToProton = async () => {
    const tools = await protonCandidates(appid);
    const ok = await confirm(
      "Switch to the Windows version",
      `${name} will run with ${tools[0].label}, and Steam downloads its Windows files. ` +
        "The two versions can keep saves in different places: let Steam Cloud finish syncing first, and check your save before you start a new game. " +
        "You can switch back in the game's Properties, Compatibility.",
      "Switch",
    );
    closedByPress();
    if (!ok) return;
    await onButton(id, "Switching…", async () => {
      const result = await forceProton(appid, tools);
      if (result.state === "set") {
        if (alive.current) {
          setProblem(null);
          setProton(result.tool);
        }
        lastActionSignal.set(`${name}: set to ${result.tool.label}`);
        return "Switched";
      }
      const text =
        result.state === "unknown"
          ? `HDRDeck asked for ${result.tool.label}, but Steam does not say whether it took it.`
          : `Steam did not take the switch (tried ${tools.map((t) => t.label).join(", ")}).`;
      if (alive.current) setProblem(text);
      lastActionSignal.set(`${name}: the switch to Proton is not confirmed`);
      return "Not confirmed by Steam";
    });
  };

  // One button for both, never disabled by its own action: the focus stays on it.
  const press = async () => {
    if (busy.current || isSamePress()) return;
    busy.current = true;
    try {
      if (proton) {
        await onButton(id, "Checking…", async () => {
          await onCheck();
          return "Still the Linux version"; // otherwise the game's normal page is here by now
        });
      } else await switchToProton();
    } finally {
      busy.current = false;
    }
  };

  return (
    <>
      <Row>
        <Field
          focusable
          label={proton ? `Set to ${proton.label}` : "Needs Proton"}
          description={
            proton
              ? "Steam has to download the Windows version now. If it does not start by itself, look for the game's update in Steam's Downloads."
              : "The Linux version is installed. ReShade and HDR mods only work with the Windows version, which Steam runs with Proton." +
                (problem ? ` ${problem} ${BY_HAND}` : "")
          }
        />
      </Row>
      <Row>
        <div className={PRIMARY_CLASS}>
          <ButtonItem layout="below" disabled={locked} onClick={press}>
            {text ?? (proton ? "Check again" : "Switch to Proton…")}
          </ButtonItem>
        </div>
      </Row>
    </>
  );
}
