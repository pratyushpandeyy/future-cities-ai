import { Suspense } from "react";
import ExploreWorkspace from "@/components/explore/ExploreWorkspace";

export default function ExplorePage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-[calc(100vh-3.5rem)] items-center justify-center bg-[#090E16] text-xs text-slate-400">
          Loading Bengaluru Explore map...
        </div>
      }
    >
      <ExploreWorkspace />
    </Suspense>
  );
}
