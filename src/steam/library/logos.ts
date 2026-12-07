// A shortcut's page holds its custom logo back until Steam has read the logo position saved with the artwork, which it
// does on the first visit of a session: the logo then appears a moment after the hero. Asking for the position of our
// games ahead of time makes a first visit look like every later one. It only reads; other apps are never asked about.
// Verified on Steam client 1792618285 (2026-12-06).
import { onGames, trackedGames } from "../core/games";
import { guarded } from "../core/intercept";
import { appsLoaded, isFn, overview } from "../core/steam";
import { Undo } from "../core/tweak";
import { logoPositionStore } from "../downloads/internals";

const HOOK = "logo-warmup";

/** Asks Steam for the logo position of each game of ours it has not been asked about since its artwork last changed. */
export function warmLogos(asked: Set<string>): void {
  const store = logoPositionStore();
  if (!store || !appsLoaded()) return;
  for (const game of trackedGames()) {
    const app = overview(game.appid);
    // The page asks only for an app with custom artwork, and a new artwork time means a new position to read.
    if (!app || !isFn(app.BHasCustomImages) || !app.BHasCustomImages()) continue;
    const key = `${game.appid}:${app.rt_custom_image_mtime ?? 0}`;
    if (asked.has(key)) continue;
    asked.add(key);
    store.GetCustomLogoPosition(app);
  }
}

export function installLogoWarmup(): Undo {
  const asked = new Set<string>();
  const warm = () => guarded(HOOK, () => warmLogos(asked));
  warm();
  const off = onGames(warm);
  return () => {
    off();
  };
}
