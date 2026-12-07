// What one of our games shows in Steam's Game Info tab: RomM's description and credits laid out as Steam lays out a
// store game's, each credit and game mode opening the store's Browse filtered to it.
import { Focusable } from "@decky/ui";
import { ReactNode } from "react";
import { FaColumns, FaUserFriends } from "react-icons/fa";
import { CreditKind } from "../../domain/catalog";
import { formatDate } from "../../domain/format";
import { gameInfoClasses, GameInfoPanel, ShortcutPortrait, steamFeature, SteamFeatureKind } from "../../steam";
import { openBrowse } from "../store/browse";
import { useDetailsState } from "./details";

const cx = (...names: (string | undefined | false)[]) => names.filter(Boolean).join(" ");

/** IGDB's game modes and the Steam feature whose icon stands for each; Steam's label is used where it means the same. */
const MODES: Record<string, { kind: SteamFeatureKind; sameAsSteam: boolean }> = {
  "Single player": { kind: "SinglePlayer", sameAsSteam: true },
  Multiplayer: { kind: "MultiPlayer", sameAsSteam: true },
  "Co-operative": { kind: "CoOp", sameAsSteam: true },
  "Massively Multiplayer Online (MMO)": { kind: "MultiPlayer", sameAsSteam: false },
  "Battle Royale": { kind: "MultiPlayer", sameAsSteam: false },
};

const CREDITS: [CreditKind, string][] = [["developer", "Developer:"], ["publisher", "Publisher:"], ["franchise", "Franchise:"]];

export const SteamGameInfo: GameInfoPanel = ({ game }) => {
  const { details } = useDetailsState(game.rom_id, true);
  const classes = gameInfoClasses();
  if (!classes) return null;
  const { info, feature } = classes;
  const names: Record<CreditKind, string[]> = { developer: details?.developers ?? [], publisher: details?.publishers ?? [], franchise: details?.franchises ?? [] };
  const summary = details?.summary.trim();
  const released = details?.released ? formatDate(details.released) : "";

  const row = (key: string, icon: ReactNode, label: string, browse?: () => void) => (
    <Focusable key={key} className={feature.Container} onActivate={browse} onOKActionDescription={browse ? "Browse" : undefined}>
      {icon}
      <div className={feature.Label}>{label}</div>
    </Focusable>
  );
  const rows = (details?.game_modes ?? []).map((mode) => {
    const steam = MODES[mode] && steamFeature(MODES[mode].kind);
    const icon = steam?.icon ?? (mode === "Split screen" ? <FaColumns className={feature.Icon} /> : <FaUserFriends className={feature.Icon} />);
    const label = steam && MODES[mode].sameAsSteam ? steam.label : mode;
    return row(mode, icon, label, () => openBrowse({ mode }));
  });
  if (details?.player_count && details.player_count !== "1") {
    rows.push(row("players", steamFeature("MultiPlayer")?.icon ?? <FaUserFriends className={feature.Icon} />, `${details.player_count} Players`));
  }

  return (
    <div className={info.Container}>
      {/* Left and right move between the credits and the feature list, which sit at different heights. */}
      <Focusable className={info.InnerContainer} flow-children="row">
        <div className={info.Portrait}>
          <ShortcutPortrait appid={game.appid} className={info.BoxArt} alt={game.name} />
        </div>
        {summary && (
          <div className={cx(info.Description, info.SectionContainer)}>
            <div className={info.GameDescription}>{summary}</div>
          </div>
        )}
        <Focusable className={cx(info.Stats, info.SectionContainer)} flow-children="column">
          {CREDITS.map(([kind, label]) => names[kind].length > 0 && (
            <div key={kind} className={info.AssociationList}>
              <div className={info.Label}>{label}</div>
              <Focusable className={info.Association} flow-children="column">
                {names[kind].map((name) => (
                  <Focusable key={name} className={info.Name} onActivate={() => openBrowse({ credit: { kind, name } })} onOKActionDescription="Browse">
                    {name}
                  </Focusable>
                ))}
              </Focusable>
            </div>
          ))}
          {released && (
            <div className={info.Release}>
              <div className={info.Label}>Release Date:</div>
              <div className={info.Date}>{released}</div>
            </div>
          )}
        </Focusable>
        {rows.length > 0 && <Focusable className={cx(info.FeaturesList, info.SectionContainer)} flow-children="column">{rows}</Focusable>}
      </Focusable>
    </div>
  );
};
