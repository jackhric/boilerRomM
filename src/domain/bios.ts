import type { EmulatorInfo } from "../api";

/** What an emulator's files are called: "BIOS", or the plainer name for keys, firmware and the like. */
export const filesTitle = (e: EmulatorInfo) => (/BIOS/.test(e.requires) ? "BIOS" : e.files_optional ? "Optional files" : "Required files");

/** Why a platform's games cannot start for want of files, or undefined when nothing is missing. */
export function playBlock(emulators: EmulatorInfo[], slug: string): { emulator: EmulatorInfo; text: string } | undefined {
  const emulator = emulators.find((e) => e.platforms.includes(slug));
  if (!emulator?.installed || !emulator.blocked_platforms.includes(slug)) return undefined;
  return { emulator, text: `${emulator.name} needs ${filesTitle(emulator) === "BIOS" ? "a BIOS" : "its required files"}.` };
}
