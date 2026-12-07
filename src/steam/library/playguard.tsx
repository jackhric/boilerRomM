// The library's Play button, greyed out with a way to the fix beside it, for one of our games whose emulator is
// missing files. Steam's button is a class inside a forwardRef its module exports; that forwardRef's render is
// answered here for shortcuts only. Steam's own element is always built, so its hooks run in the same order whether or
// not a game is blocked, and it is what shows unless the app has said the game is blocked.
// Verified on Steam client 1794536281 (2026-12-06).
import { DialogButton, findClassModule, Focusable } from "@decky/ui";
import { createElement, ReactNode, useEffect, useReducer } from "react";
import { FaExclamationTriangle } from "react-icons/fa";
import { intercept } from "../core/intercept";
import { findExport, isFn, isShortcutId } from "../core/steam";
import { Undo } from "../core/tweak";

const HOOK = "play-guard";
const WARNING = "#e8b43a";
const MUTED = "#8b929a";

/** Why one of our games cannot start, and the way to fix it. */
export type PlayBlock = { text: string; action: string; run(): void };

let blocks = new Map<number, PlayBlock>();
const listeners = new Set<() => void>();
const same = (a: Map<number, PlayBlock>, b: Map<number, PlayBlock>) =>
  a.size === b.size && [...a].every(([k, v]) => b.get(k)?.text === v.text && b.get(k)?.action === v.action);

/** Which of our games are blocked, by appid. Open pages redraw when this changes. */
export function setPlayBlocks(next: Map<number, PlayBlock>) {
  const changed = !same(blocks, next);
  blocks = next;
  if (changed) for (const l of [...listeners]) l();
}

function useBlock(appid: number): PlayBlock | undefined {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    listeners.add(redraw);
    return () => void listeners.delete(redraw);
  }, []);
  return blocks.get(appid);
}

type Classes = Record<string, string>;
const classModule = (has: string[]): Classes | undefined => {
  try {
    return (findClassModule((m: any) => has.every((k) => typeof m?.[k] === "string")) as Classes | void) ?? undefined;
  } catch {
    return undefined;
  }
};
const cx = (...names: (string | undefined)[]) => names.filter(Boolean).join(" ");

function Blocked({ block }: { block: PlayBlock }) {
  const play = classModule(["PlayButtonContainer", "PlayButton", "ButtonRemoteText", "Disabled"]);
  const page = classModule(["AppActionButton", "ActionButtonAndStatusPanel"]);
  return (
    <Focusable flow-children="row" autoFocus style={{ display: "flex", alignItems: "center", gap: 12 }}>
      <div className={cx(page?.AppActionButton, play?.PlayButtonContainer, play?.Disabled)}>
        <div className={cx(play?.PlayButton, play?.ButtonChild, play?.HasRemoteText)}>
          <svg viewBox="0 0 36 36" width="36" height="36" fill="currentColor" aria-hidden="true"><path d="M10 6l20 12-20 12z" /></svg>
          <div className={play?.RemotePlayTextContainer}>
            <div className={play?.ButtonText}>
              Play
              <div className={cx(play?.ButtonText, play?.ButtonRemoteText)} style={{ display: "flex", alignItems: "center", gap: 6, color: MUTED }}>
                <FaExclamationTriangle color={WARNING} style={{ width: 12, height: 12, flex: "0 0 auto" }} />{block.text}
              </div>
            </div>
          </div>
        </div>
      </div>
      <DialogButton style={{ width: "auto", minWidth: 140, height: 48, padding: "0 28px" }} onClick={block.run}>{block.action}</DialogButton>
    </Focusable>
  );
}

type Render = (props: any, ref: unknown) => ReactNode;

function Gate({ original, props, fwdRef }: { original: Render; props: any; fwdRef: unknown }) {
  const steam = original(props, fwdRef);
  const block = useBlock(props?.overview?.appid);
  return block ? <Blocked block={block} /> : <>{steam}</>;
}

function actionButton(): any {
  return findExport((e) => !!e && typeof e === "object" && isFn(e.render) && /navigator:/.test(String(e.render)) && /instance:/.test(String(e.render)) && String(e.render).length < 300);
}

export function installPlayGuard(): Undo {
  const wrapper = actionButton();
  if (!wrapper) return () => {};
  const original: Render = wrapper.render;
  // Decided per app, never per render: a shortcut always goes through the Gate, so the hooks of one button never change.
  return intercept(HOOK, wrapper, "render", (args) => isShortcutId(args[0]?.overview?.appid), (args) => createElement(Gate, { original, props: args[0], fwdRef: args[1] }));
}
