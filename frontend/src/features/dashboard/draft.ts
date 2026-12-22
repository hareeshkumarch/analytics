import { useEffect } from "react";
import { create } from "zustand";
import type { Layout } from "@/features/dashboard/layout";

export interface Edit {
  layout: Layout;
  removed: string[];
}

export interface Draft {
  version: number;
  past: Edit[];
  present: Edit;
  future: Edit[];
}

export const beginDraft = (version: number, layout: Layout): Draft => ({ version, past: [], present: { layout, removed: [] }, future: [] });

export const hasChanges = (draft: Draft): boolean => draft.past.length > 0;

export function applyEdit(draft: Draft, next: Edit): Draft {
  return { ...draft, past: [...draft.past, draft.present], present: next, future: [] };
}

export function undo(draft: Draft): Draft {
  const previous = draft.past[draft.past.length - 1];
  return previous ? { ...draft, past: draft.past.slice(0, -1), present: previous, future: [draft.present, ...draft.future] } : draft;
}

export function redo(draft: Draft): Draft {
  const [next, ...future] = draft.future;
  return next ? { ...draft, past: [...draft.past, draft.present], present: next, future } : draft;
}

interface DraftStore {
  drafts: Record<string, Draft | undefined>;
  setDraft: (dashboardId: string, draft: Draft | undefined) => void;
}

export const useDraftStore = create<DraftStore>((set) => ({
  drafts: {},
  setDraft: (dashboardId, draft) => set((s) => ({ drafts: { ...s.drafts, [dashboardId]: draft } })),
}));

export function useUnsavedDraftWarning() {
  const unsaved = useDraftStore((s) => Object.values(s.drafts).some((draft) => draft && hasChanges(draft)));
  useEffect(() => {
    if (!unsaved) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);
}
