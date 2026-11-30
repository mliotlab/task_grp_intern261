import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";

import { authApi, type Credentials, type User } from "../api/auth";
import { auth, UNAUTHORIZED_EVENT } from "../api/client";
import { AuthContext, type AuthState } from "./context";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() => auth.token);
  const [user, setUser] = useState<User | null>(null);

  // The API client clears the stored token on a 401; mirror that in React state.
  useEffect(() => {
    const onUnauthorized = () => {
      setToken(null);
      setUser(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    authApi
      .me()
      .then((me) => {
        if (!cancelled) setUser(me);
      })
      .catch(() => {
        // A 401 signs the user out through UNAUTHORIZED_EVENT; other errors keep the session.
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const login = useCallback(async (credentials: Credentials) => {
    const res = await authApi.login(credentials);
    auth.token = res.access_token;
    setToken(res.access_token);
  }, []);

  const register = useCallback(
    async (credentials: Credentials) => {
      await authApi.register(credentials);
      await login(credentials);
    },
    [login],
  );

  const logout = useCallback(() => {
    auth.token = null;
    setToken(null);
    setUser(null);
  }, []);

  const value = useMemo<AuthState>(
    () => ({ token, user, isAuthenticated: token !== null, login, register, logout }),
    [token, user, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
