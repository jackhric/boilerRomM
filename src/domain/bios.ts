import type { EmulatorInfo } from "../api";

/** What an emulator's files are called: "BIOS", or the plainer name for keys, firmware and the like. */
export const filesTitle = (e: EmulatorInfo) => (/BIOS/.test(e.requires) ? "BIOS" : e.files_optional ? "Optional files" : "Required files");
