import { Suspense } from "react";
import NeighbourhoodDossier from "@/components/neighbourhood/NeighbourhoodDossier";

export default function NeighbourhoodPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-5xl px-6 py-12 text-xs text-slate-400">
          Loading cell dossier...
        </div>
      }
    >
      <NeighbourhoodDossier />
    </Suspense>
  );
}
