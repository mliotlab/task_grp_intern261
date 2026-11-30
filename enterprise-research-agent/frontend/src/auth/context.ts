import { createContext, useContext } from "react";

import type { Credentials, User } from "../api/auth";

export interface AuthState {
  token: string | null;
  /** Loaded from GET /v1/auth/me after sign-in; null while loading or if the call failed. */
  user: User | null;
  isAuthenticated: boolean;
  login: (credentials: Credentials) => Promise<void>;
  register: (credentials: Credentials) => Promise<void>;
  logout: () => void;
}

export const AuthContext = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
