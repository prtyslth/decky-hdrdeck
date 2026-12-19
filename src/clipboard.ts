/**
 * Copies text in Steam's UI. navigator.clipboard is not always allowed in the
 * Quick Access Menu, so a selected, off-screen textarea is the fallback.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    // fall through
  }
  const el = document.createElement("textarea");
  el.value = text;
  el.setAttribute("readonly", "");
  el.style.position = "fixed";
  el.style.left = "-9999px";
  document.body.appendChild(el);
  try {
    el.select();
    return document.execCommand("copy");
  } catch (e) {
    return false;
  } finally {
    el.remove();
  }
}
