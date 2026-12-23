import { create } from "zustand";

export interface ToastItem {
  id: number;
  text: string;
  leaving?: boolean;
}

interface ToastState {
  toasts: ToastItem[];
  push: (text: string) => void;
  dismiss: (id: number) => void;
}

const VISIBLE_MS = 4500;
const EXIT_MS = 150;
let nextId = 1;

export const useToastStore = create<ToastState>((set, get) => ({
  toasts: [],
  push: (text) => {
    const id = nextId++;
    set((s) => ({ toasts: [...s.toasts, { id, text }].slice(-3) }));
    if (typeof window !== "undefined") window.setTimeout(() => get().dismiss(id), VISIBLE_MS);
  },
  dismiss: (id) => {
    const target = get().toasts.find((t) => t.id === id);
    if (!target || target.leaving) return;
    set((s) => ({ toasts: s.toasts.map((t) => (t.id === id ? { ...t, leaving: true } : t)) }));
    const remove = () => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    if (typeof window !== "undefined") window.setTimeout(remove, EXIT_MS);
    else remove();
  },
}));

export function toast(text: string): void {
  useToastStore.getState().push(text);
}
