import { allowList, IDLE_SNAPSHOT } from "./display-snapshot";

/**
 * How the till and the customer's screen talk (doc 29 §4.1, ADR-064): two windows of the same
 * app on the same device, through a BroadcastChannel. No server is involved, so it works
 * offline and adds no delay to a sale.
 *
 * The till sends snapshots and a regular "ping". The display sends exactly one message,
 * "hello" (send me what you are showing); it has no way to change a sale. If the till goes
 * quiet (closed, asleep) the display falls back to the idle screen, and the thank-you screen
 * returns to idle by itself.
 */

export const CHANNEL_NAME = "acpos-customer-display";
export const PING_MS = 10_000;
export const QUIET_MS = 30_000;
export const THANKS_MS = 8_000;

const browserChannel = () => new BroadcastChannel(CHANNEL_NAME);
const realTimers = { setTimeout: (...a) => setTimeout(...a), clearTimeout: (id) => clearTimeout(id), setInterval: (...a) => setInterval(...a), clearInterval: (id) => clearInterval(id) };

/** True where the browser has BroadcastChannel (every current browser and Electron). */
export function channelSupported() {
  return typeof BroadcastChannel === "function";
}

/** The till's side. `publish(snapshot)` on every change; late displays are caught up. */
export function createTillSender({ createChannel = browserChannel, timers = realTimers } = {}) {
  const channel = createChannel();
  let last = { ...IDLE_SNAPSHOT };
  const send = () => channel.postMessage({ type: "snapshot", snapshot: last });
  channel.onmessage = (event) => {
    if (event.data?.type === "hello") send();
  };
  const ping = timers.setInterval(() => channel.postMessage({ type: "ping" }), PING_MS);
  return {
    publish(snapshot) {
      last = allowList(snapshot);
      send();
    },
    close() {
      timers.clearInterval(ping);
      channel.close();
    },
  };
}

/**
 * The display's side. `onSnapshot` gets an allow-listed snapshot each time the screen should
 * change, including the fall-backs to idle.
 */
export function createDisplayReceiver({ onSnapshot, createChannel = browserChannel, timers = realTimers }) {
  const channel = createChannel();
  let quiet = null;
  let thanks = null;

  const listenForQuiet = () => {
    timers.clearTimeout(quiet);
    quiet = timers.setTimeout(() => show({ ...IDLE_SNAPSHOT }), QUIET_MS);
  };
  const show = (snapshot) => {
    timers.clearTimeout(thanks);
    thanks = null;
    if (snapshot.phase === "thanks") thanks = timers.setTimeout(() => onSnapshot({ ...IDLE_SNAPSHOT }), THANKS_MS);
    onSnapshot(snapshot);
  };

  channel.onmessage = (event) => {
    const message = event.data;
    if (message?.type === "snapshot") {
      listenForQuiet();
      show(allowList(message.snapshot));
    } else if (message?.type === "ping") {
      listenForQuiet();
    }
    // Anything else is ignored: the display obeys nothing.
  };
  channel.postMessage({ type: "hello" });
  listenForQuiet();

  return {
    close() {
      timers.clearTimeout(quiet);
      timers.clearTimeout(thanks);
      channel.close();
    },
  };
}
