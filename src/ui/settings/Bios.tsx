// An emulator's BIOS files, shown under its name on the Emulators page and managed from its menu.
import { MenuItem, MenuSeparator, Navigation } from "@decky/ui";
import { ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { FaCheck, FaExclamationTriangle } from "react-icons/fa";
import { biosAvailable, BiosFile, EmulatorInfo, installBios, State, uninstallBios } from "../../api";
import { filesTitle } from "../../domain/bios";
import { emulatorFilesRoute } from "../../domain/routes";
import { C } from "../kit/tokens";
import { confirm, run } from "./common";

export const WARNING = C.warning;
export const PLATFORM_NAMES: Record<string, string> = { saturn: "Saturn", segacd: "Sega CD", "3do": "3DO" };

export { filesTitle };

/** A heading over a group of a context menu's items; the focus passes over it. */
export function MenuLabel({ icon, children }: { icon?: string; children: string }) {
  return (
    <MenuItem bInteractableItem={false} disabled>
      <span style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 14, color: C.description }}>
        {icon && <img src={icon} width={20} height={20} style={{ objectFit: "contain", flex: "0 0 auto" }} />}
        {children}
      </span>
    </MenuItem>
  );
}

/** One muted line, titled by what the files are: a check when all are there, a warning when one it needs is missing. */
export function biosLine(e: EmulatorInfo): ReactNode {
  if (!e.installed || !e.bios.length) return null;
  const missing = e.bios.filter((b) => !b.ready);
  const installed = !missing.length && (e.bios.length > 1 || e.firmware_installed);
  const optional = !installed && e.files_optional;
  const title = filesTitle(e);
  const text = installed ? "Installed" : optional ? (title === "BIOS" ? "Optional" : "Not installed") : e.bios.length > 1 && missing.length ? `${missing.map((b) => PLATFORM_NAMES[b.platform] ?? b.platform).join(", ")} missing` : "Missing";
  const warn = !installed && !optional;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6, color: C.description }}>
      {installed && <FaCheck size={12} color={C.green} style={{ flex: "0 0 auto" }} />}
      {warn && <FaExclamationTriangle size={12} color={WARNING} style={{ flex: "0 0 auto" }} />}
      <span>{title}: {text}</span>
    </div>
  );
}

/** The files on the RomM server each emulator could install, by emulator id, and a way to look again. */
export function useBiosFiles(state: State): [Record<string, BiosFile[]>, () => void] {
  const [files, setFiles] = useState<Record<string, BiosFile[]>>({});
  const live = useRef(true);
  const rescan = useCallback(() => void biosAvailable().then((f) => live.current && setFiles(f)).catch(() => {}), []);
  useEffect(() => {
    live.current = true;
    rescan();
    return () => {
      live.current = false;
    };
  }, [state.account.paired, state.library.loaded_at]);
  return [files, rescan];
}

/** The BIOS group of an emulator's menu; nothing for one that needs no files. */
export function biosMenuItems(e: EmulatorInfo, files: BiosFile[], rescan: () => void): ReactNode[] {
  if (!e.bios.length) return [];
  const installed = e.bios.some((b) => b.ready);
  const title = filesTitle(e);
  const uninstall = () => confirm(`Remove ${e.name}'s ${title === "BIOS" ? "BIOS" : "files"}?`, "They are removed from this device. They stay on your RomM server.", "Remove", run(() => uninstallBios(e.id)));
  return [
    <MenuSeparator key="bios-sep" />,
    <MenuLabel key="bios-label">{title}</MenuLabel>,
    <MenuItem key="bios-install" disabled={!files.length} onSelected={run(() => installBios(e.id, []))}>{files.length ? "Install from RomM" : "Not on RomM"}</MenuItem>,
    <MenuItem key="bios-manage" onSelected={() => Navigation.Navigate(emulatorFilesRoute(e.id))}>Manage…</MenuItem>,
    <MenuItem key="bios-rescan" onSelected={rescan}>Rescan</MenuItem>,
    <MenuItem key="bios-uninstall" tone="destructive" disabled={!installed} onSelected={uninstall}>Remove</MenuItem>,
  ];
}
