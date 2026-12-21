import type { ReactNode } from "react";
import { ScenarioProvider } from "@/lib/scenario/ScenarioContext";
import TopNav from "./TopNav";

export default function AppShell({ children }: { children: ReactNode }) {
  return (
    <ScenarioProvider>
      <div className="flex min-h-screen flex-col bg-[#090E16] text-slate-100">
        <TopNav />
        <div className="flex-1">{children}</div>
      </div>
    </ScenarioProvider>
  );
}
