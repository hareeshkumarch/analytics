"use client";

import React, { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Icon } from "@/components/Icon";
import { textBtnCls } from "@/components/ui";
import type { KeptNote } from "@/features/ask/askTypes";
import { apiFetch, errorMessage } from "@/lib/api/client";
import { toast } from "@/lib/toast";
import { workspacePath } from "@/lib/workspace";

/** Rules this answer kept as notes on the data source, each with a way to take it back. */
export function KeptNotes({
  notes,
  workspaceId,
  snapshotId,
  sourceId,
}: {
  notes: KeptNote[];
  workspaceId: string;
  snapshotId: string;
  sourceId: string | null;
}) {
  const qc = useQueryClient();
  const [undone, setUndone] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState<string | null>(null);

  async function undo(noteId: string) {
    setBusy(noteId);
    try {
      await apiFetch(workspacePath(workspaceId, `/snapshots/${encodeURIComponent(snapshotId)}/notes/${encodeURIComponent(noteId)}`), {
        method: "DELETE",
      });
      setUndone((done) => new Set(done).add(noteId));
      toast("Note removed. New questions won't use it.");
      await qc.invalidateQueries({ queryKey: ["dataset-notes", workspaceId, sourceId] });
    } catch (error) {
      toast(`Couldn't remove the note: ${errorMessage(error)}`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <ul aria-label="Notes kept for this data" className="space-y-1.5">
      {notes.map((note) => (
        <li key={note.noteId} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 rounded-lg bg-ink/[0.04] px-3 py-2 text-sm text-body">
          <Icon name={undone.has(note.noteId) ? "x" : "check"} className="h-3.5 w-3.5 shrink-0 self-center text-secondary" />
          <span className="min-w-0 flex-1">
            {undone.has(note.noteId) ? "Removed: " : "Kept for later questions: "}
            <span className={undone.has(note.noteId) ? "line-through" : "text-ink"}>{note.text}</span>
          </span>
          {!undone.has(note.noteId) && (
            <button
              type="button"
              className={textBtnCls}
              disabled={busy === note.noteId}
              aria-label={`Undo keeping the note: ${note.text}`}
              onClick={() => void undo(note.noteId)}
            >
              {busy === note.noteId ? "Removing…" : "Undo"}
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
