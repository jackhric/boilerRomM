import { ConfirmModal, Dropdown, Menu, MenuItem, Navigation, showContextMenu, showModal } from "@decky/ui";
import { SettingsSection } from "../../steam";
import { useEffect, useRef, useState } from "react";
import { FaDownload, FaGithub, FaSyncAlt } from "react-icons/fa";
import { BiosFile, checkEmulatorUpdates, EmulatorInfo, EmulatorVersion, emulatorVersions, installEmulator, resetEmulator, State, uninstallEmulator, updateAllEmulators } from "../../api";
import { GITHUB_SIGNIN_ROUTE } from "../../domain/routes";
import { emulatorLogo } from "../emulatorLogos";
import { biosLine, biosMenuItems, MenuLabel, useBiosFiles } from "./Bios";
import { run } from "./common";
import { BarButton, RowButton, RowControls, RowFill, RowMoreButton, SettingsBody, SettingsRow, StatusBar } from "../kit/settings";

const BUSY_TEXT: Record<Exclude<EmulatorInfo["busy"], "">, string> = { queued: "Waiting to install…", update_queued: "Waiting to update…", checking: "Checking for updates…", installing: "Installing…", removing: "Removing firmware…", firmware: "Installing automatically detected firmware. This may take a few minutes…", uninstalling: "Uninstalling…", resetting: "Resetting…", fetching: "Getting BIOS…" };

/** The line under the name: what it emulates, then where it stands. */
function subtitle(e: EmulatorInfo) {
  const state = e.busy ? BUSY_TEXT[e.busy] : !e.installed ? "Not installed" : e.version_name;
  return (
    <>
      <div>{[e.system, state].filter(Boolean).join("  ·  ")}</div>
      {!e.busy && biosLine(e)}
    </>
  );
}

function confirmReset(e: EmulatorInfo) {
  showModal(
    <ConfirmModal
      strTitle={`Reset ${e.name}?`}
      strDescription={`${e.name}'s settings go back to boilerRomM's defaults. Saves, save states and BIOS files are kept.`}
      strOKButtonText="Reset"
      onOK={run(() => resetEmulator(e.id))}
    />,
  );
}

const versionLabel = (v: EmulatorVersion) => `${v.name || v.tag}${v.tested ? "  ·  recommended" : v.prerelease ? "  ·  pre-release" : ""}`;

const installedBuild = (e: EmulatorInfo): EmulatorVersion => ({ tag: e.version, name: e.version_name, prerelease: false, published: "", tested: false });

/** The builds on offer, asked for only when the menu opens: every list is a lookup against GitHub's hourly limit. */
function useVersions(e: EmulatorInfo) {
  const [listed, setListed] = useState<{ versions: EmulatorVersion[]; error: string }>();
  const opening = useRef<(() => void) | undefined>(undefined);
  useEffect(() => {
    // The menu reads its options when it opens, so it opens once they are rendered.
    opening.current?.();
    opening.current = undefined;
  }, [listed]);
  const load = (then: () => void) => {
    opening.current = then;
    emulatorVersions(e.id).then(setListed).catch((err) => setListed({ versions: [], error: String(err?.message ?? err) }));
  };
  const versions = listed?.versions ?? [];
  const withInstalled = !e.version || versions.some((v) => v.tag === e.version) ? versions : [installedBuild(e), ...versions];
  return { versions: withInstalled, error: listed?.error ?? "", load };
}

/** Everything but choosing and installing a build; new per-emulator settings go here. */
function showMore(e: EmulatorInfo, files: BiosFile[], rescan: () => void, target: HTMLElement) {
  showContextMenu(
    <Menu label={e.name}>
      <MenuLabel icon={emulatorLogo(e.id)}>Emulator</MenuLabel>
      <MenuItem disabled={!e.configured} onSelected={() => confirmReset(e)}>Reset</MenuItem>
      <MenuItem onSelected={run(() => installEmulator(e.id, e.version))}>Reinstall</MenuItem>
      <MenuItem tone="destructive" onSelected={run(() => uninstallEmulator(e.id))}>Uninstall</MenuItem>
      {biosMenuItems(e, files, rescan)}
    </Menu>,
    target,
  );
}

/** Asks which build to install, the recommended one first. Without a list (offline, or GitHub said no) it installs that one. */
async function chooseInstall(e: EmulatorInfo, target: HTMLElement) {
  const versions = (await emulatorVersions(e.id).catch(() => undefined))?.versions ?? [];
  if (!versions.length) return run(() => installEmulator(e.id))();
  showContextMenu(
    <Menu label={`Install ${e.name}`}>
      {versions.map((v) => <MenuItem key={v.tag} onSelected={run(() => installEmulator(e.id, v.tag))}>{versionLabel(v)}</MenuItem>)}
    </Menu>,
    target,
  );
}

function Actions({ e, files, rescan }: { e: EmulatorInfo; files: BiosFile[]; rescan: () => void }) {
  const { versions, error, load } = useVersions(e);
  const busy = !!e.busy;
  const options = [
    ...(versions.length ? versions : [installedBuild(e)]).map((v) => ({ data: v.tag, label: versionLabel(v) })),
    ...(error ? [{ data: "", label: error }] : []),
  ];
  if (!e.installed) {
    return (
      <RowControls swapKey={e.installed}>
        <RowButton icon={<FaDownload />} disabled={busy} onClick={(target) => void chooseInstall(e, target)}>Install</RowButton>
      </RowControls>
    );
  }
  return (
    <RowControls swapKey={e.installed}>
      <RowFill>
        <Dropdown
          menuLabel={`${e.name} version`}
          disabled={busy}
          rgOptions={options}
          selectedOption={e.version}
          onMenuWillOpen={load}
          // The closed control shows the bare version; what kind of build it is only matters while choosing.
          renderButtonValue={() => e.version_name}
          onChange={(o) => o.data && o.data !== e.version && run(() => installEmulator(e.id, o.data))()}
        />
      </RowFill>
      <RowMoreButton label={`More for ${e.name}`} disabled={busy} onClick={(target) => showMore(e, files, rescan, target)} />
    </RowControls>
  );
}

const clock = (seconds: number) => new Date(seconds * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function updatesLine(state: State): string {
  const count = state.emulators.filter((e) => e.installed && e.update).length;
  if (state.updates.checking) return "Checking for updates…";
  if (count) return count === 1 ? "1 update available" : `${count} updates available`;
  return state.updates.checked_at ? "All emulators are up to date" : `${state.emulators.filter((e) => e.installed).length} emulators installed`;
}

/** Above the list, not one of its rows: where the emulators stand, and what acts on all of them. */
function StatusStrip({ state }: { state: State }) {
  const { github } = state;
  useEffect(() => void checkEmulatorUpdates().catch(() => {}), []);
  const updatable = state.emulators.filter((e) => e.installed && e.update && !e.busy);
  const who = github.signed_in ? `Signed in as ${github.user || "your account"}` : "Not signed in";
  const limit = github.limited_until ? `  ·  rate limited until ${clock(github.limited_until)}` : "";
  return (
    <StatusBar title={updatesLine(state)} detail={<><FaGithub />{who + limit}</>}>
      {github.available && !github.signed_in && (
        <BarButton icon={<FaGithub />} onClick={() => Navigation.Navigate(GITHUB_SIGNIN_ROUTE)}>Sign in to GitHub</BarButton>
      )}
      <BarButton icon={<FaSyncAlt />} disabled={!updatable.length} onClick={run(updateAllEmulators)}>Update all</BarButton>
    </StatusBar>
  );
}

export function Emulators({ state }: { state: State }) {
  const [files, rescan] = useBiosFiles(state);
  return (
    <SettingsBody>
      <StatusStrip state={state} />
      <SettingsSection title="Emulators">
        {state.emulators.map((e) => (
          <SettingsRow key={e.id} logo={emulatorLogo(e.id)} dimmed={!e.installed} title={e.name} subtitle={subtitle(e)} error={e.error}>
            <Actions e={e} files={files[e.id] ?? []} rescan={rescan} />
          </SettingsRow>
        ))}
      </SettingsSection>
    </SettingsBody>
  );
}
