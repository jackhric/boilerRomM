import { ButtonItem, Navigation, TextField } from "@decky/ui";
import { useEffect, useState } from "react";
import { setRomsDir, State } from "../../api";
import { formatSize } from "../../domain/format";
import { MANAGE_GAMES_ROUTE } from "../../domain/routes";
import { SettingsSection } from "../../steam";
import { RowButton, RowControls, SettingsBody, SettingsRow } from "../kit/settings";
import { run } from "./common";

function Folder({ state }: { state: State }) {
  const current = state.downloads.roms_dir;
  const [dir, setDir] = useState(current);
  useEffect(() => setDir(current), [current]);
  const { used_bytes, free_bytes, total_bytes } = state.storage;
  return (
    <SettingsSection title="This device">
      <TextField
        label="ROM folder"
        value={dir}
        spellCheck={false}
        onChange={(e) => setDir(e.target.value)}
        description={state.roms_dir_exists ? "One subfolder per system." : "This folder is made when the first game downloads."}
      />
      {dir.trim() !== current && <ButtonItem layout="below" onClick={run(() => setRomsDir(dir))}>Save folder</ButtonItem>}
      <SettingsRow title="Games on this device" subtitle={used_bytes ? formatSize(used_bytes) : "Nothing yet"} />
      <SettingsRow title="Free space" subtitle={total_bytes ? `${formatSize(free_bytes)} free of ${formatSize(total_bytes)}` : "Unknown"} />
    </SettingsSection>
  );
}

// Steam's own Storage page manages our games; the list on its own page is the fallback.
function Games({ state }: { state: State }) {
  const count = state.installs.length;
  return (
    <SettingsSection title="Games">
      <SettingsRow title="Manage games" subtitle={count ? "Use if Steam's Storage settings don't work." : "No games on this device"}>
        {count > 0 && (
          <RowControls>
            <RowButton onClick={() => Navigation.Navigate(MANAGE_GAMES_ROUTE)}>Open</RowButton>
          </RowControls>
        )}
      </SettingsRow>
    </SettingsSection>
  );
}

export function Storage({ state }: { state: State }) {
  return (
    <SettingsBody>
      <Folder state={state} />
      <Games state={state} />
    </SettingsBody>
  );
}
