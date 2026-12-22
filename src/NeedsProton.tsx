// A game whose Linux version is installed: ReShade and the mods only work in the Windows one.
import { ButtonItem, Field } from "@decky/ui";
import { useEffect, useState } from "react";
import { Row } from "./layout";
import { ProtonTool, currentTool, forceTool, isProton, stableProton } from "./proton";
import { lastActionSignal, onButton, useButtonText } from "./store";

interface Props {
  appid: number;
  name: string;
  locked: boolean;
  confirm: (title: string, description: string, ok: string) => Promise<boolean>;
}

const BY_HAND = "In Steam, open the game's Properties, Compatibility, and force the use of a Proton version there.";

export function NeedsProton({ appid, name, locked, confirm }: Props) {
  // The Proton Steam uses for the game already; its Windows files are still missing then.
  const [proton, setProton] = useState<ProtonTool | null>(null);
  const [failed, setFailed] = useState(false);
  const id = `use-proton-${appid}`;
  const text = useButtonText(id);

  useEffect(() => {
    let alive = true;
    currentTool(appid).then((tool) => alive && isProton(tool) && setProton(tool));
    return () => {
      alive = false;
    };
  }, [appid]);

  const useProton = async () => {
    const tool = await stableProton(appid);
    if (!tool) return setFailed(true);
    const ok = await confirm(
      "Switch to the Windows version",
      `${name} will run with ${tool.label}, and Steam downloads its Windows files. ` +
        "The two versions can keep saves in different places: let Steam Cloud finish syncing first, and check your save before you start a new game. " +
        "Reset game can switch back.",
      "Switch",
    );
    if (!ok) return;
    await onButton(id, "Switching…", async () => {
      const done = await forceTool(appid, tool);
      setFailed(!done);
      if (done) setProton(tool);
      lastActionSignal.set(done ? `${name}: set to ${tool.label}` : `${name}: Steam did not confirm ${tool.label}`);
      return done ? "Switched" : "Not confirmed by Steam";
    });
  };

  if (proton) {
    return (
      <Row>
        <Field
          focusable
          label={`Set to ${proton.label}`}
          description="Steam has to download the Windows version now. If it does not start by itself, look for the game's update in Steam's Downloads. Open this game again when it is done."
        />
      </Row>
    );
  }
  return (
    <>
      <Row>
        <Field
          focusable
          label="Needs Proton"
          description={
            "The Linux version is installed. ReShade and HDR mods only work with the Windows version, which Steam runs with Proton." +
            (failed ? ` Steam did not take the switch. ${BY_HAND}` : "")
          }
        />
      </Row>
      <Row>
        <ButtonItem layout="below" disabled={locked} onClick={useProton}>
          {text ?? "Switch to Proton…"}
        </ButtonItem>
      </Row>
    </>
  );
}
