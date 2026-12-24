import { create } from "zustand";
import type { LiveEvent } from "../api/client";

interface LiveState {
  connected: boolean;
  events: LiveEvent[];
  // Bumped on every new event so pages can refetch their numbers.
  tick: number;
  setConnected: (v: boolean) => void;
  seed: (events: LiveEvent[]) => void;
  push: (e: LiveEvent) => void;
}

export const useLive = create<LiveState>((set) => ({
  connected: false,
  events: [],
  tick: 0,
  setConnected: (connected) => set({ connected }),
  seed: (events) => set({ events }),
  push: (e) =>
    set((s) => ({ events: [e, ...s.events.filter((x) => x.id !== e.id)].slice(0, 50), tick: s.tick + 1 })),
}));
