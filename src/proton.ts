// Switches a game from its Linux version to the Windows one, by forcing Proton in Steam.

export interface ProtonTool {
  /** Steam's internal name. */
  name: string;
  /** What Steam's compatibility settings call it. */
  label: string;
}

/**
 * The stable Proton among the versions Steam offers for a game: "Proton Stable" if there is one,
 * otherwise the highest number without "beta" or the like, otherwise Experimental. Other builds
 * (e.g. GE-Proton) are never picked.
 */
export function pickProton(tools: ProtonTool[]): ProtonTool | null {
  const stable = tools.find((t) => /^proton[ -]stable\b/i.test(t.label));
  if (stable) return stable;
  const version = (t: ProtonTool) => /^proton (\d+)\.(\d+)(?:-(\d+)[a-z]?)?$/i.exec(t.label.trim())?.slice(1).map((n) => Number(n ?? 0));
  const numbered = tools
    .map((tool) => ({ tool, v: version(tool) }))
    .filter((e): e is { tool: ProtonTool; v: number[] } => !!e.v)
    .sort((a, b) => b.v[0] - a.v[0] || b.v[1] - a.v[1] || b.v[2] - a.v[2]);
  return numbered[0]?.tool ?? tools.find((t) => /^proton experimental$/i.test(t.label.trim())) ?? null;
}

/** Valve's Proton versions, best first, for Steam clients that no longer list what they have. */
const KNOWN: ProtonTool[] = [
  { name: "proton_11", label: "Proton 11.0" },
  { name: "proton_10", label: "Proton 10.0" },
  { name: "proton_experimental", label: "Proton Experimental" },
];

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** The Proton versions to switch a game to, best first: the stable one Steam lists, or the known ones. */
export async function protonCandidates(appid: number): Promise<ProtonTool[]> {
  try {
    // Newer Steam clients do not have this call any more.
    const tools = await Promise.race([SteamClient.Apps.GetAvailableCompatTools?.(appid), wait(4000)]);
    const listed = (tools || []).map((t) => ({ name: String(t.strToolName ?? ""), label: String(t.strDisplayName ?? "") })).filter((t) => t.name);
    const best = pickProton(listed);
    if (best) return [best];
  } catch (e) {
    console.error("[HDRDeck] GetAvailableCompatTools failed", e);
  }
  return KNOWN;
}

/** The compatibility tool Steam uses for a game, null when there is none, undefined when Steam does not answer. */
export function currentTool(appid: number, timeoutMs = 2000): Promise<ProtonTool | null | undefined> {
  return new Promise((resolve) => {
    let registration: { unregister(): void } | undefined;
    const finish = (tool: ProtonTool | null | undefined) => {
      clearTimeout(timer);
      // The callback can fire before the registration has been returned.
      setTimeout(() => registration?.unregister?.(), 0);
      resolve(tool);
    };
    const timer = setTimeout(() => finish(undefined), timeoutMs);
    try {
      registration = SteamClient.Apps.RegisterForAppDetails(appid, (details) => {
        if (!details || details.strCompatToolName === undefined) return finish(undefined);
        const name = details.strCompatToolName;
        finish(name ? { name, label: details.strCompatToolDisplayName || name } : null);
      });
    } catch (e) {
      console.error("[HDRDeck] RegisterForAppDetails failed", e);
      finish(undefined);
    }
  });
}

/** Whether a tool is a Proton: Linux games can have one too (the Steam Linux Runtime). */
export const isProton = (tool: ProtonTool | null | undefined): tool is ProtonTool => !!tool && /proton/i.test(`${tool.name} ${tool.label}`);

export type Switched =
  /** Steam reports this Proton. */
  | { state: "set"; tool: ProtonTool }
  /** It was asked to use this one, but does not say what it uses. */
  | { state: "unknown"; tool: ProtonTool }
  /** It took none of them. */
  | { state: "refused" };

/**
 * Forces the first tool Steam takes. Any Proton it reports counts: Steam may name a tool like
 * "Proton Stable" by the version behind it. A name it does not know leaves the game without one, so
 * the next is tried; but only when Steam does answer, or a good choice would be overwritten.
 */
export async function forceProton(appid: number, tools: ProtonTool[]): Promise<Switched> {
  for (const tool of tools) {
    try {
      SteamClient.Apps.SpecifyCompatTool(appid, tool.name);
    } catch (e) {
      console.error("[HDRDeck] SpecifyCompatTool failed", e);
      return { state: "refused" };
    }
    let answered = false;
    const until = Date.now() + 5000;
    while (Date.now() < until) {
      const now = await currentTool(appid);
      if (isProton(now)) return { state: "set", tool: now };
      answered = answered || now !== undefined;
      await wait(300);
    }
    if (!answered) return { state: "unknown", tool };
  }
  return { state: "refused" };
}
