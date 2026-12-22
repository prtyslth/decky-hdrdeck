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
  const version = (t: ProtonTool) => /^proton (\d+)\.(\d+)(?:-(\d+))?$/i.exec(t.label.trim())?.slice(1).map((n) => Number(n ?? 0));
  const numbered = tools
    .map((tool) => ({ tool, v: version(tool) }))
    .filter((e): e is { tool: ProtonTool; v: number[] } => !!e.v)
    .sort((a, b) => b.v[0] - a.v[0] || b.v[1] - a.v[1] || b.v[2] - a.v[2]);
  return numbered[0]?.tool ?? tools.find((t) => /^proton experimental$/i.test(t.label.trim())) ?? null;
}

/** The Proton to switch a game to, or null when Steam does not say or has none. */
export async function stableProton(appid: number): Promise<ProtonTool | null> {
  try {
    const tools = await Promise.race([
      SteamClient.Apps.GetAvailableCompatTools(appid),
      new Promise<null>((resolve) => setTimeout(() => resolve(null), 4000)), // never leave the button without an answer
    ]);
    return pickProton((tools ?? []).map((t) => ({ name: String(t.strToolName ?? ""), label: String(t.strDisplayName ?? "") })).filter((t) => t.name));
  } catch (e) {
    console.error("[HDRDeck] GetAvailableCompatTools failed", e);
    return null;
  }
}

/** The compatibility tool Steam uses for a game, or null when there is none or Steam does not answer. */
export function currentTool(appid: number, timeoutMs = 2000): Promise<ProtonTool | null> {
  return new Promise((resolve) => {
    let registration: { unregister(): void } | undefined;
    const finish = (tool: ProtonTool | null) => {
      clearTimeout(timer);
      // The callback can fire before the registration has been returned.
      setTimeout(() => registration?.unregister?.(), 0);
      resolve(tool);
    };
    const timer = setTimeout(() => finish(null), timeoutMs);
    try {
      registration = SteamClient.Apps.RegisterForAppDetails(appid, (details) => {
        const name = details?.strCompatToolName;
        finish(name ? { name, label: details.strCompatToolDisplayName || name } : null);
      });
    } catch (e) {
      console.error("[HDRDeck] RegisterForAppDetails failed", e);
      finish(null);
    }
  });
}

/** Whether a tool is a Proton: Linux games can have one too (the Steam Linux Runtime). */
export const isProton = (tool: ProtonTool | null) => !!tool && /proton/i.test(`${tool.name} ${tool.label}`);

/**
 * Forces the tool and returns the Proton Steam then reports, or null if it reports none. Any Proton
 * counts: Steam may name a tool like "Proton Stable" by the version behind it.
 */
export async function forceProton(appid: number, tool: ProtonTool): Promise<ProtonTool | null> {
  try {
    SteamClient.Apps.SpecifyCompatTool(appid, tool.name);
  } catch (e) {
    console.error("[HDRDeck] SpecifyCompatTool failed", e);
    return null;
  }
  for (let i = 0; i < 10; i++) {
    const now = await currentTool(appid);
    if (isProton(now)) return now;
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  return null;
}
