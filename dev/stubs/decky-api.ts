// Stand-in for @decky/api that talks to dev/server.py instead of Decky Loader.
type Listener = (...args: any[]) => any;
const listeners: Record<string, Set<Listener>> = {};
let cursor = 0;

async function poll() {
  try {
    const res = await fetch(`/events?since=${cursor}`);
    const data = await res.json();
    cursor = data.next;
    for (const [event, args] of data.events) listeners[event]?.forEach((fn) => fn(...args));
  } catch (e) {
    /* server gone */
  }
  setTimeout(poll, 150);
}
poll();

export const callable =
  <Args extends any[] = [], Return = void>(method: string) =>
  async (...args: Args): Promise<Return> => {
    const res = await fetch("/call", { method: "POST", body: JSON.stringify({ method, args }) });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error);
    return data.result as Return;
  };

export function addEventListener(event: string, listener: Listener) {
  (listeners[event] ??= new Set()).add(listener);
  return listener;
}

export function removeEventListener(event: string, listener: Listener) {
  listeners[event]?.delete(listener);
}

export const toaster = {
  toast({ title, body }: { title: string; body: string }) {
    const w = window as any;
    (w.__toasts ??= []).push(body);
    const item = document.createElement("li");
    item.textContent = `${title}: ${body}`;
    document.getElementById("toasts")?.appendChild(item);
  },
};

export async function openFilePicker() {
  const path = (window as any).__pickFile;
  if (!path) throw new Error("picker closed");
  return { path, realpath: path };
}

export const definePlugin = (fn: any) => fn;

// Routes the plugin registers; dev/entry.tsx shows the one Navigation.Navigate picked.
export const routerHook = {
  addRoute(path: string, component: any) {
    ((window as any).__routes ??= {})[path] = component;
  },
  removeRoute(path: string) {
    delete (window as any).__routes?.[path];
  },
};
