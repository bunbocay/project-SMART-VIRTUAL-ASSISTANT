import { cookies } from "next/headers";
import { getMemoryStore } from "@/lib/store";
import { UserAccount, UserRole } from "@/types/donation";

export const SESSION_COOKIE_NAME = "donation_session";

export interface SessionUser {
  id: number;
  username: string;
  display_name: string;
  role: UserRole;
}

export const ROLE_LABELS: Record<UserRole, string> = {
  donor: "Người quyên góp",
  recipient: "Người nhận quyên góp",
  admin: "Admin",
};

export function toSessionUser(user: UserAccount): SessionUser {
  return {
    id: user.id,
    username: user.username,
    display_name: user.display_name,
    role: user.role,
  };
}

export async function getCurrentUser(): Promise<SessionUser | null> {
  const cookieStore = await cookies();
  const raw = cookieStore.get(SESSION_COOKIE_NAME)?.value;
  if (!raw) return null;

  try {
    const parsed = JSON.parse(raw) as SessionUser;
    if (!parsed?.id || !parsed?.role) return null;
    const store = getMemoryStore();
    const exists = store.users.find((u) => u.id === parsed.id && u.role === parsed.role);
    return exists ? toSessionUser(exists) : parsed;
  } catch {
    return null;
  }
}
