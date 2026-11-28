import { NextResponse } from "next/server";
import { getCurrentUser } from "@/lib/auth";
import { getMemoryStore } from "@/lib/store";

export async function GET() {
  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ error: "Vui lòng đăng nhập" }, { status: 401 });
  }

  const store = getMemoryStore();
  if (user.role === "donor") {
    return NextResponse.json({
      handovers: store.handovers.filter((h) => h.donor_user_id === user.id),
    });
  }
  if (user.role === "recipient") {
    return NextResponse.json({
      handovers: store.handovers.filter((h) => h.recipient_user_id === user.id),
    });
  }

  return NextResponse.json({ handovers: store.handovers });
}
