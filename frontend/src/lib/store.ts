import { create } from "zustand";
import type { RunMode } from "@/lib/types";

interface TransientUiState {
  draftQuestion: string;
  runMode: RunMode;
  setDraftQuestion: (q: string) => void;
  setRunMode: (mode: RunMode) => void;
}

export const useUiStore = create<TransientUiState>((set) => ({
  draftQuestion: "",
  runMode: "quick",
  setDraftQuestion: (draftQuestion) => set({ draftQuestion }),
  setRunMode: (runMode) => set({ runMode }),
}));
