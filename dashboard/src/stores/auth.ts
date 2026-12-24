import { create } from "zustand";
import type { User } from "../api/client";

/** The access token lives only in memory (not localStorage, where any injected script could read it).
 *  A reload restores the session from the httpOnly refresh cookie. */
interface AuthState {
  token: string | null;
  user: User | null;
  booting: boolean;
  setSession: (token: string, user: User) => void;
  clear: () => void;
  setBooting: (v: boolean) => void;
}

export const useAuth = create<AuthState>((set) => ({
  token: null,
  user: null,
  booting: true,
  setSession: (token, user) => set({ token, user }),
  clear: () => set({ token: null, user: null }),
  setBooting: (booting) => set({ booting }),
}));

export const can = {
  edit: (u: User | null) => u?.role === "admin",
  mark: (u: User | null) => u?.role === "admin" || u?.role === "teacher",
  staff: (u: User | null) => !!u && ["admin", "teacher", "viewer"].includes(u.role),
};
