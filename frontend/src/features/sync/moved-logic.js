/** Pure rules for "This business has moved" (step 9.4, doc 25 §5.4). */

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

/** The address as an origin a person may be sent to (https; plain http only to this
 * computer), or null. The server checks it too; a till never follows anything else. */
export function safeAddress(text) {
  try {
    const url = new URL(text);
    const secure = url.protocol === "https:" || (url.protocol === "http:" && LOOPBACK.has(url.hostname));
    if (!secure || url.username || url.password) return null;
    return url.origin;
  } catch {
    return null;
  }
}

/**
 * What to show, or null. A browser keeps its data by address, so what is still waiting (or
 * needs attention) would be left behind: `ready` is false until nothing is waiting. The
 * desktop app keeps everything when it switches, so it is always ready.
 *
 * @param {{ movedTo?: string, here?: string, desktop?: boolean, waiting?: number,
 *           needsAttention?: number }} state
 */
export function movedNotice({ movedTo, here, desktop = false, waiting = 0, needsAttention = 0 }) {
  const address = safeAddress(movedTo);
  if (!address || address === here) return null;
  const unsent = desktop ? 0 : waiting;
  return {
    address,
    host: new URL(address).host,
    waiting: unsent,
    leftBehind: desktop ? 0 : needsAttention,
    ready: unsent === 0,
  };
}
