import { describe, expect, it, vi } from "vitest";

import { installState, installSteps, promptInstall, subscribeInstall, watchInstall } from "./install";

describe("install", () => {
  it("is nothing to offer inside the installed or desktop app", () => {
    expect(installState({ acposDesktop: {} })).toBe("installed");
    expect(installState({ matchMedia: () => ({ matches: true }) })).toBe("installed");
    expect(installState({ navigator: { standalone: true } })).toBe("installed");
  });

  it("keeps the browser's offer, asks once, and knows when it is installed", async () => {
    const target = new EventTarget();
    watchInstall(target);
    const heard = vi.fn();
    const stop = subscribeInstall(heard);
    expect(installState({})).toBe("manual");

    const offer = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
      prompt: vi.fn(),
      userChoice: Promise.resolve({ outcome: "dismissed" }),
    });
    target.dispatchEvent(offer);
    expect(offer.defaultPrevented).toBe(true);
    expect(installState({})).toBe("ready");

    await promptInstall();
    await promptInstall();
    expect(offer.prompt).toHaveBeenCalledTimes(1);
    expect(installState({})).toBe("manual");

    target.dispatchEvent(new Event("appinstalled"));
    expect(installState({})).toBe("installed");
    expect(heard).toHaveBeenCalled();
    stop();
  });

  it("says how where there is no offer", () => {
    expect(installSteps("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)")).toMatch(/Add to Home Screen/);
    expect(installSteps("Mozilla/5.0 (Windows NT 10.0)")).toMatch(/browser's menu/);
  });
});
