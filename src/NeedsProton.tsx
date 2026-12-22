// A game whose Linux version is installed: ReShade and the mods only work in the Windows one.
// One step at a time: the row says where things are, and the button is only ever an action.
import { ButtonItem, Field, Navigation } from "@decky/ui";
import { useEffect, useRef } from "react";
import { windowsReady } from "./backend";
import { PRIMARY_CLASS, Row } from "./layout";
import { currentTool, forceProton, isProton, protonCandidates } from "./proton";
import { ProtonStep, closedByPress, isSamePress, lastActionSignal, protonSteps, setProtonStep, useSignal } from "./store";

interface Props {
  appid: number;
  name: string;
  locked: boolean;
  /** Reads the game again, with a rescan. */
  onCheck: () => Promise<void>;
  confirm: (title: string, description: string, ok: string) => Promise<boolean>;
}

const BY_HAND = "In Steam, open the game's Properties, Compatibility, and force the use of a Proton version there.";
/** How often to look whether Steam has finished the download. */
const CHECK_MS = 8000;
const DOWNLOADS_ROUTE = "/library/downloads";

// Games whose confirmation is open or whose switch runs; outside, like the steps.
const busy = new Set<number>();

const stepOf = (appid: number): ProtonStep => protonSteps.get()[appid] ?? { step: "needed" };

async function switchToProton(appid: number, name: string, confirm: Props["confirm"]) {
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
  setProtonStep(appid, { step: "switching", label: tools[0].label });
  const result = await forceProton(appid, tools);
  if (result.state === "set") {
    setProtonStep(appid, { step: "waiting", label: result.tool.label });
    lastActionSignal.set(`${name}: set to ${result.tool.label}`);
    return;
  }
  const problem =
    result.state === "unknown"
      ? `HDRDeck asked for ${result.tool.label}, but Steam does not say whether it took it.`
      : `Steam did not take the switch (tried ${tools.map((t) => t.label).join(", ")}).`;
  setProtonStep(appid, { step: "needed", problem });
  lastActionSignal.set(`${name}: the switch to Proton is not confirmed`);
}

export function NeedsProton({ appid, name, locked, onCheck, confirm }: Props) {
  const now = useSignal(protonSteps)[appid] ?? { step: "needed" };
  const check = useRef(onCheck);
  check.current = onCheck;

  // What Steam uses may have been changed outside HDRDeck, in either direction.
  useEffect(() => {
    currentTool(appid).then((tool) => {
      const step = stepOf(appid);
      if (busy.has(appid) || tool === undefined) return;
      if (isProton(tool)) setProtonStep(appid, { step: "waiting", label: tool.label });
      else if (step.step === "waiting") setProtonStep(appid, { step: "needed" });
    });
  }, [appid]);

  // Go on by itself once the Windows version is complete.
  useEffect(() => {
    if (now.step !== "waiting") return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const look = async () => {
      let ready = false;
      try {
        ready = await windowsReady(appid);
      } catch (e) {
        console.error("[HDRDeck] windows_ready failed", e); // looked at again below
      }
      if (stopped) return;
      if (ready) {
        closedByPress(); // Install takes this button's place: a press meant for this one must not reach it
        await check.current();
      }
      if (!stopped) timer = setTimeout(look, CHECK_MS);
    };
    timer = setTimeout(look, CHECK_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [appid, now.step]);

  // One button for every step, never disabled by its own action: the focus stays on it.
  const press = async () => {
    if (busy.has(appid) || isSamePress()) return;
    if (now.step === "waiting") {
      Navigation.Navigate(DOWNLOADS_ROUTE);
      Navigation.CloseSideMenus();
      return;
    }
    busy.add(appid);
    try {
      await switchToProton(appid, name, confirm);
    } finally {
      busy.delete(appid);
    }
  };

  const row = {
    needed: {
      label: "Needs Proton",
      description: "The Linux version is installed. HDR mods only work with the Windows version, which Steam runs with Proton.",
    },
    switching: { label: "Switching to Proton", description: "Waiting for Steam to confirm. This can take a few seconds." },
    waiting: {
      label: "Waiting for the Windows version",
      description:
        `Steam now uses ${now.step === "waiting" ? now.label : "Proton"} and has to download the Windows version. ` +
        "This page goes on by itself when that is done. If nothing is downloading, start the game's update in Downloads.",
    },
  }[now.step];

  return (
    <>
      <Row>
        <Field
          focusable
          label={row.label}
          description={now.step === "needed" && now.problem ? `${now.problem} ${BY_HAND}` : row.description}
        />
      </Row>
      <Row>
        <div className={PRIMARY_CLASS}>
          <ButtonItem layout="below" disabled={locked} onClick={press}>
            {now.step === "waiting" ? "Open Downloads" : "Switch to Proton…"}
          </ButtonItem>
        </div>
      </Row>
    </>
  );
}
