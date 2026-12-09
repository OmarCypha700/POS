/**
 * When to sync (doc 06 §4). Does not rely on the Background Sync API, which most browsers
 * do not offer: the app syncs while it is open.
 *
 * - at start-up
 * - when the network comes back (`online`)
 * - when the tab becomes visible again
 * - 2 s after a sale (`nudge`), so quick successive sales go in one batch
 * - every 30 s while anything is waiting to be sent
 * - every 5 min otherwise, to refresh prices and stock
 *
 * @param {{ engine: ReturnType<import("./engine").createSyncEngine>, target?: object,
 *           doc?: object, waitingIntervalMs?: number, idleIntervalMs?: number,
 *           debounceMs?: number }} options
 */
export function startSyncScheduler({
  engine,
  target = globalThis.window,
  doc = globalThis.document,
  waitingIntervalMs = 30_000,
  idleIntervalMs = 5 * 60_000,
  debounceMs = 2_000,
}) {
  let stopped = false;
  let debounce = null;
  let lastRun = 0;

  const run = (options) => {
    if (stopped) return;
    lastRun = Date.now();
    engine.syncNow(options).catch(() => {}); // the engine records errors for the status display
  };

  const onOnline = () => run({ retryNow: true }); // don't wait out back-off once back online
  const onVisible = () => {
    if (doc?.visibilityState === "visible") run();
  };
  target?.addEventListener?.("online", onOnline);
  doc?.addEventListener?.("visibilitychange", onVisible);

  const timer = setInterval(async () => {
    if (stopped || engine.isSyncing) return;
    const { waiting } = await engine.status();
    if (waiting > 0 || Date.now() - lastRun >= idleIntervalMs) run();
  }, waitingIntervalMs);

  run();

  return {
    /** Call after recording a sale. */
    nudge() {
      clearTimeout(debounce);
      debounce = setTimeout(() => run(), debounceMs);
    },
    stop() {
      stopped = true;
      clearTimeout(debounce);
      clearInterval(timer);
      target?.removeEventListener?.("online", onOnline);
      doc?.removeEventListener?.("visibilitychange", onVisible);
    },
  };
}
