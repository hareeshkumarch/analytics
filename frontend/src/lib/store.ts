import { create } from "zustand";
import type { RunMode } from "@/lib/types";

interface TransientUiState {
  sidebarCollapsed: boolean;
  draftQuestion: string;
  runMode: RunMode;
  lastPinnedTo: string | null;
  toggleSidebar: () => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  setDraftQuestion: (q: string) => void;
  setRunMode: (mode: RunMode) => void;
  setLastPinnedTo: (dashboardId: string) => void;
}

export const useUiStore = create<TransientUiState>((set) => ({
  sidebarCollapsed: false,
  draftQuestion: "",
  runMode: "quick",
  lastPinnedTo: null,
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setSidebarCollapsed: (sidebarCollapsed) => set({ sidebarCollapsed }),
  setDraftQuestion: (draftQuestion) => set({ draftQuestion }),
  setRunMode: (runMode) => set({ runMode }),
  setLastPinnedTo: (lastPinnedTo) => set({ lastPinnedTo }),
}));
