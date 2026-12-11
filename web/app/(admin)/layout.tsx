import type { ReactNode } from "react";
import { redirect } from "next/navigation";

import { AdminSidebar } from "@/components/layout/AdminSidebar";
import { AIChatModal } from "@/components/ai/AIChatModal";
import { getViewer } from "@/lib/auth/session";

export default async function AdminLayout({ children }: Readonly<{ children: ReactNode }>) {
  const viewer = await getViewer();
  if (!viewer || !viewer.isAdmin) {
    redirect("/admin-login");
  }

  return (
    <div className="app-frame">
      <AdminSidebar />
      <main className="main-canvas">
        {children}
        <AIChatModal />
      </main>
    </div>
  );
}
