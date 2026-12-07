// One emulator's BIOS or other required files: a row for each thing it needs, with what to do about it on the right.
import { Menu, MenuItem, showContextMenu, SteamSpinner, useParams } from "@decky/ui";
import { useEffect, useState } from "react";
import { FaCheck, FaExclamationTriangle, FaSyncAlt, FaTrash } from "react-icons/fa";
import { BiosRow, biosFiles, EmulatorInfo, installBios, removeBiosFile } from "../../api";
import { formatSize } from "../../domain/format";
import { SettingsSection, useTransparentHeader } from "../../steam";
import { useBackendState } from "../../state";
import { emulatorLogo } from "../emulatorLogos";
import { Page } from "../kit";
import { Guard } from "../kit/guard";
import { BarButton, RowButton, RowControls, RowMoreButton, SettingsBody, SettingsRow, StatusBar } from "../kit/settings";
import { C } from "../kit/tokens";
import { filesTitle, MenuLabel, WARNING } from "./Bios";
import { confirm, run } from "./common";

const line = (...parts: string[]) => parts.filter(Boolean).join("  ·  ");
const total = (files: { size: number }[]) => files.reduce((n, f) => n + f.size, 0);

function subtitle(r: BiosRow) {
  const names = r.device.map((f) => f.name).join(", ") || r.files;
  const size = total(r.device);
  const note = !r.ready && r.optional ? "Optional" : "";
  return (
    <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
      {r.ready ? <FaCheck size={12} color={C.green} /> : !r.optional && <FaExclamationTriangle size={12} color={WARNING} />}
      {line(names, size ? formatSize(size) : "", note)}
    </span>
  );
}

function chooseFile(e: EmulatorInfo, r: BiosRow, target: HTMLElement) {
  showContextMenu(
    <Menu label={r.label}>
      <MenuLabel>{r.ready ? "Use another file" : "Install a file"}</MenuLabel>
      {r.options.map((o) => (
        <MenuItem key={o.id} disabled={o.installed} onSelected={run(() => installBios(e.id, [o.id]))}>
          {line(o.name, o.size ? formatSize(o.size) : "", o.installed ? "Installed" : o.recommended ? "Recommended" : "")}
        </MenuItem>
      ))}
    </Menu>,
    target,
  );
}

function FileRow({ e, r }: { e: EmulatorInfo; r: BiosRow }) {
  const busy = !!e.busy;
  const names = r.device.map((f) => f.name);
  const remove = () => confirm(`Remove ${names.join(", ")}?`, "It stays on your RomM server.", "Remove", run(() => removeBiosFile(e.id, r.platform, names)));
  const best = r.options.find((o) => o.recommended) ?? r.options[0];
  return (
    <SettingsRow title={r.label} subtitle={subtitle(r)}>
      <RowControls swapKey={r.ready}>
        {r.ready
          ? <RowButton danger icon={<FaTrash />} disabled={busy} onClick={remove}>Remove</RowButton>
          : <RowButton disabled={busy || !best} onClick={run(() => installBios(e.id, [best.id]))}>{best ? "Install" : "Not on RomM"}</RowButton>}
        {r.options.length > 1 && <RowMoreButton label={`More for ${r.label}`} disabled={busy} onClick={(target) => chooseFile(e, r, target)} />}
      </RowControls>
    </SettingsRow>
  );
}

function summary(e: EmulatorInfo, rows: BiosRow[]): string {
  const ready = rows.filter((r) => r.ready).length;
  if (ready === rows.length) return rows.length === 1 ? `${filesTitle(e)} installed` : "All files installed";
  return `${ready} of ${rows.length} files installed`;
}

function Files({ e }: { e: EmulatorInfo }) {
  const [data, setData] = useState<{ rows: BiosRow[]; error: string }>();
  const load = () => void biosFiles(e.id).then(setData).catch(() => {});
  // The backend pushes new state whenever a file comes or goes; the rows follow it.
  const key = JSON.stringify([e.bios, e.busy, e.firmware_installed]);
  useEffect(load, [key]);
  if (!data) return <SteamSpinner />;

  const { rows, error } = data;
  const missing = rows.filter((r) => !r.ready && !r.optional).map((r) => r.label);
  const installable = rows.some((r) => !r.ready && r.options.length);
  const busy = e.busy === "fetching" ? "Installing…" : e.busy === "removing" ? "Removing…" : "";
  const detail = busy || e.error || error || (missing.length ? `${missing.join(", ")} missing` : "");
  return (
    <SettingsBody>
      <StatusBar title={summary(e, rows)} detail={detail}>
        <BarButton disabled={!!e.busy || !installable} onClick={run(() => installBios(e.id, []))}>Install all</BarButton>
        <BarButton icon={<FaSyncAlt />} disabled={!!e.busy} onClick={load}>Rescan</BarButton>
      </StatusBar>
      <SettingsSection title="Files">
        {rows.map((r) => <FileRow key={r.label} e={e} r={r} />)}
      </SettingsSection>
    </SettingsBody>
  );
}

function EmulatorFiles() {
  useTransparentHeader();
  const { id } = useParams<{ id: string }>();
  const e = useBackendState()?.emulators.find((x) => x.id === id);
  if (!e) return <Page><SteamSpinner /></Page>;
  return (
    <Page>
      <div style={{ padding: "56px 24px 24px" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 14, paddingBottom: 16 }}>
          <img src={emulatorLogo(e.id)} width={40} height={40} style={{ objectFit: "contain" }} />
          <div>
            <div style={{ fontSize: 28, fontWeight: 700, color: "#fff" }}>{e.name}</div>
            <div style={{ fontSize: 16, color: C.description }}>{filesTitle(e)}</div>
          </div>
        </div>
        <Files e={e} />
      </div>
    </Page>
  );
}

export function EmulatorFilesPage() {
  return <Guard what="this emulator's files"><EmulatorFiles /></Guard>;
}
