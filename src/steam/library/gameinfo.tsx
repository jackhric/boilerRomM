// A shortcut's Game Info tab says its details are unavailable. For our games the app draws RomM's in that panel, in
// Steam's frame and with Steam's own classes and feature icons; every other app gets Steam's panel.
// Verified on Steam client 1792618285 (2026-12-06).
import { findClassModule } from "@decky/ui";
import { FC, ReactNode, useState } from "react";
import { TrackedGame, trackedGame } from "../core/games";
import { intercept, PASS } from "../core/intercept";
import { findExport, isFn, localize } from "../core/steam";
import { Undo } from "../core/tweak";

const HOOK = "game-info";

export type GameInfoPanel = FC<{ game: TrackedGame }>;

type Classes = Record<string, string>;
const classModule = (has: string[]): Classes | undefined => {
  try {
    return (findClassModule((m: any) => has.every((k) => typeof m?.[k] === "string")) as Classes | void) ?? undefined;
  } catch {
    return undefined;
  }
};

/** Steam's class names for the Game Info panel (`info`) and for one row of its feature list (`feature`). */
export function gameInfoClasses(): { info: Classes; feature: Classes } | undefined {
  const info = classModule(["AssociationList", "FeaturesList", "GameDescription", "Portrait"]);
  const feature = classModule(["Container", "Icon", "Label", "ExtraMargin"]);
  return info && feature ? { info, feature } : undefined;
}

export type SteamFeatureKind = "SinglePlayer" | "MultiPlayer" | "CoOp";
const FEATURE_TOKENS: Record<SteamFeatureKind, string> = {
  SinglePlayer: "#AppDetails_Feature_SinglePlayer",
  MultiPlayer: "#AppDetails_Feature_MultiPlayer",
  CoOp: "#AppDetails_Feature_CoOp",
};
const FEATURE_IDS = 64;
export type SteamFeature = { icon: ReactNode; label: string };
let features: Map<SteamFeatureKind, SteamFeature> | undefined;

/**
 * Steam's icon and label for a store feature. Its row component takes a feature id and an app; ids are tried in turn
 * (from 1: 0 is none) on an app that claims every feature and matched by the label they render. An id this build lacks
 * costs one console assertion, once per load.
 */
export function steamFeature(kind: SteamFeatureKind): SteamFeature | undefined {
  if (!features) {
    features = new Map();
    const Row = findExport((e) => isFn(e) && /suppresstooltip/.test(String(e.prototype?.render)));
    const wanted = new Map(Object.entries(FEATURE_TOKENS).map(([k, token]) => [localize(token, ""), k as SteamFeatureKind]));
    wanted.delete("");
    const everything = { BHasStoreCategory: () => true };
    for (let id = 1; Row && id < FEATURE_IDS && features.size < wanted.size; id++) {
      try {
        const el = new Row({ overview: everything, feature: id, minimode: false, suppresstooltip: true }).render();
        const label = el?.props?.toolTipContent;
        const found = wanted.get(label);
        const icon = Array.isArray(el?.props?.children) ? el.props.children.find((c: unknown) => c && (c as any).type !== "div") : undefined;
        if (found && icon) features.set(found, { icon, label });
      } catch {
        // not a feature this build has
      }
    }
  }
  return features.get(kind);
}

const cx = (...names: (string | undefined)[]) => names.filter(Boolean).join(" ");

/** The shortcut's portrait capsule as Steam stores it, in the frame of Steam's own app image (grey until it loads). */
export function ShortcutPortrait({ appid, className, alt }: { appid: number; className?: string; alt: string }) {
  const [ext, setExt] = useState(0);
  const exts = ["png", "jpg"];
  const art = classModule(["PortraitImage", "LandscapeImage", "GreyBackground", "Image"]);
  return (
    <div className={cx(art?.Container, art?.GreyBackground, art?.PortraitImage, className)}>
      {ext < exts.length && (
        <img className={cx(art?.Image, art?.Visibility, art?.Visible, art?.NoTransitions)} alt={alt} src={`/customimages/${appid}p.${exts[ext]}`} onError={() => setExt((n) => n + 1)} />
      )}
    </div>
  );
}

function panelClass(): any {
  return findExport((e) => isFn(e) && isFn(e.prototype?.setBoxHeight) && isFn(e.prototype?.onCollapseStarted) && isFn(e.prototype?.render));
}

const frameClasses = () => classModule(["AppGameInfoContainer", "GameInfoShadow", "Glassy"]);

export function installGameInfo(Panel: GameInfoPanel): Undo {
  const cls = panelClass();
  if (!cls) return () => {};
  // The panel is a MobX observer: its first render pins Steam's render to the instance. Ours is answered here on every
  // render instead, so Steam's render only ever runs, and pins itself, for an app that is not ours.
  return intercept(
    HOOK,
    cls.prototype,
    "render",
    function () {
      return !!trackedGame(this?.props?.overview?.appid);
    },
    function () {
      const game = trackedGame(this.props.overview.appid);
      const frame = frameClasses();
      // Its mount and unmount size the panel through this ref: without it, leave the panel to Steam.
      const ref = this.m_contentRef;
      if (!game || !frame || !ref || typeof ref !== "object" || !("current" in ref)) return PASS;
      const { expand, collapsible } = this.props;
      const height = collapsible === false ? "" : expand ? `${this.state?.gameInfoHeight ?? 0}px` : "0px";
      const open = expand ? frame.AppDetailsExpanded : frame.AppDetailsCollapsed;
      return (
        <div ref={ref} className={cx(frame.AppGameInfoContainer, open, frame.Glassy)} style={{ height }}>
          <Panel key={game.appid} game={game} />
          <div className={frame.GameInfoShadow} />
        </div>
      );
    },
  );
}
