import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, getRefreshToken, setSessionLostHandler, setTokens } from '../api/client';
import { readTokens, readUser, type UserResponse } from '../api/types';

interface AuthState {
  user: UserResponse | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (username: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [loading, setLoading] = useState(() => getRefreshToken() !== null);

  useEffect(() => {
    setSessionLostHandler(() => setUser(null));
    if (!getRefreshToken()) return;
    api.GET('/users/me')
      .then(({ data }) => setUser(readUser(data)))
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const { data: tokens } = await api.POST('/auth/login', { body: { email, password } });
    setTokens(readTokens(tokens));
    const { data: user } = await api.GET('/users/me');
    setUser(readUser(user));
  }, []);

  const register = useCallback(
    async (username: string, email: string, password: string) => {
      await api.POST('/auth/register', { body: { username, email, password } });
      await login(email, password);
    },
    [login],
  );

  const logout = useCallback(async () => {
    const refreshToken = getRefreshToken();
    try {
      if (refreshToken) await api.POST('/auth/logout', { body: { refreshToken } });
    } finally {
      setTokens(null);
      setUser(null);
    }
  }, []);

  const value = useMemo(() => ({ user, loading, login, register, logout }), [user, loading, login, register, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}
