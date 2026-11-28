"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { UserRole } from "@/types/donation";

export interface ClientUser {
  id: number;
  username: string;
  display_name: string;
  role: UserRole;
}

interface AuthContextValue {
  user: ClientUser | null;
  loading: boolean;
  adminEditMode: boolean;
  toggleAdminEditMode: () => void;
  refreshUser: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  loading: true,
  adminEditMode: false,
  toggleAdminEditMode: () => {},
  refreshUser: async () => {},
  logout: async () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<ClientUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [adminEditMode, setAdminEditMode] = useState(false);

  const refreshUser = useCallback(async () => {
    try {
      const res = await fetch("/api/auth/me", { cache: "no-store" });
      const data = await res.json();
      const loadedUser: ClientUser | null = data.user ?? null;
      setUser(loadedUser);
      if (loadedUser?.role === "admin") {
        const saved = typeof window !== "undefined" ? localStorage.getItem("admin_edit_mode") : null;
        setAdminEditMode(saved === "true");
      } else {
        setAdminEditMode(false);
      }
    } catch {
      setUser(null);
      setAdminEditMode(false);
    } finally {
      setLoading(false);
    }
  }, []);

  const toggleAdminEditMode = useCallback(() => {
    setAdminEditMode((prev) => {
      const next = !prev;
      if (typeof window !== "undefined") {
        localStorage.setItem("admin_edit_mode", String(next));
      }
      return next;
    });
  }, []);

  const logout = useCallback(async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    if (typeof window !== "undefined") {
      localStorage.removeItem("admin_edit_mode");
    }
    setUser(null);
    setAdminEditMode(false);
  }, []);

  useEffect(() => {
    refreshUser();
  }, [refreshUser]);

  return (
    <AuthContext.Provider
      value={{ user, loading, adminEditMode, toggleAdminEditMode, refreshUser, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
