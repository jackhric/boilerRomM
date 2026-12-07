// Connects the backend to Steam for as long as the plugin is loaded.
import { downloadControl, getState, launchTarget, onProgress, onState, State } from "../api";
import { Navigation } from "@decky/ui";
import { playBlock } from "../domain/bios";
import { emulatorFilesRoute } from "../domain/routes";
import { ensureArt, ensureShortcut, GameInfoPanel, installSteam, launchIfRequested, PlayBlock, publishDownloads, setPlayBlocks, shrinkStoredArt, steamDiagnostics, steamProgress, syncSteam, toastOutcome } from "../steam";
import { download, removeFromDevice } from "./games";
import { shortcutRepair } from "./shortcuts";

/** Art stored before it was scaled to Steam's sizes is scaled now, one game at a time, once per load. */
async function shrinkAll(s: State) {
  for (const i of s.installs ?? []) {
    if (!i.appid) continue;
    await shrinkStoredArt(i.appid).catch(() => []);
  }
}

const setUp = (emulatorId: string, text: string): PlayBlock => ({ text, action: "Set up", run: () => Navigation.Navigate(emulatorFilesRoute(emulatorId)) });

/** Our installed games that cannot start because their emulator is missing files, by appid. */
function playBlocks(s: State): Map<number, PlayBlock> {
  const out = new Map<number, PlayBlock>();
  for (const i of s.installed ?? []) {
    const slug = s.library.games.find((g) => g.rom_id === i.rom_id)?.slug;
    const block = slug ? playBlock(s.emulators, slug) : undefined;
    if (block) out.set(i.appid, setUp(block.emulator.id, block.text));
  }
  return out;
}

/**
 * `onState` sees each new state together with the one before it; `gameInfo` is what our games show in Steam's Game
 * Info tab. Returns what undoes everything.
 */
export function start(onStateChange: (next: State, previous: State | undefined) => void, gameInfo: GameInfoPanel): () => void {
  let latest: State | undefined;
  const demoBlocks = new Map<number, PlayBlock>();
  const stopSteam = installSteam({
    control: (action, appid, value) => downloadControl(action, appid, value),
    uninstall: (rom_id) => removeFromDevice(rom_id),
    gameInfo,
  });
  const repair = shortcutRepair(() => latest?.installs ?? []);
  const follow = (s: State) => {
    latest = s;
    syncSteam({ downloads: s.downloads.items, installs: s.installs ?? [], installed: s.installed ?? [] });
    setPlayBlocks(new Map([...playBlocks(s), ...demoBlocks]));
    repair.check();
  };
  const offState = onState((s) => {
    onStateChange(s, latest);
    follow(s);
  });
  const offProgress = onProgress((p) => {
    steamProgress(p);
    toastOutcome(p, latest?.library.games.find((g) => g.rom_id === p.rom_id)?.name ?? "boilerRomM");
    // A multi-file game's launch file is only known once it is on disk.
    if (p.status === "done" && p.appid) {
      void launchTarget(p.rom_id)
        .then(ensureShortcut)
        .finally(() => launchIfRequested(p.appid));
    }
  });
  getState()
    .then((s) => {
      follow(s);
      // The Downloads rows show the wide art, which the previous instance's undo cleared.
      for (const d of s.downloads.items) if (d.appid) ensureArt(d.appid, d.name);
      void shrinkAll(s);
    })
    .catch(() => {});
  // Test hook for the Decky Toolkit (cef_evaluate): the same calls the UI makes.
  // publish feeds the Downloads page a made-up list (e.g. a download held at 40%) until the next backend event.
  // blockPlay(appid) shows any shortcut's Play button as blocked (blockPlay() clears it), to see it without a real game.
  const blockPlay = (appid?: number) => {
    demoBlocks.clear();
    if (appid) demoBlocks.set(appid, setUp("pcsx2", "PCSX2 needs a BIOS."));
    setPlayBlocks(new Map([...(latest ? playBlocks(latest) : []), ...demoBlocks]));
  };
  (window as any).__boilerRomM = { download, remove: removeFromDevice, getState, publish: publishDownloads, steam: steamDiagnostics, blockPlay };
  return () => {
    delete (window as any).__boilerRomM;
    repair.stop();
    stopSteam();
    offState();
    offProgress();
  };
}
