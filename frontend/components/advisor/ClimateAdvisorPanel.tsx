"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Loader2,
  RotateCcw,
  Send,
  Sparkles,
} from "lucide-react";
import {
  ADVISOR_EVIDENCE_CATEGORY_META,
  BackendApiError,
  groupAdvisorEvidence,
  queryClimateAdvisor,
  resolveGroundedAnalysis,
  type AdvisorQueryRequest,
  type AdvisorResponse,
} from "@/lib/api";

export interface ClimateAdvisorContext {
  /** Stable key identifying the active spatial/scenario context. */
  contextKey: string;
  /** Short human-readable summary of the bound context shown in the header. */
  contextSummary: string;
  /** Optional spatial-scope disclosure note (e.g. centroid vs ward). */
  scopeNote?: string;
  /** Structured backend query fields bound to this route/selection. */
  requestContext: Omit<AdvisorQueryRequest, "query_text">;
  /** Contextual suggested analytical questions (one-click). */
  suggestedQuestions: string[];
  /** Optional follow-up prompts shown after an answer is returned (retains bound context). */
  followUpQuestions?: string[];
}

export interface ClimateAdvisorPanelProps {
  title?: string;
  subtitle?: string;
  context: ClimateAdvisorContext;
  variant?: "compact" | "editorial";
  placeholder?: string;
  /** Optional override for unit testing or custom transport. */
  onQueryOverride?: (
    payload: AdvisorQueryRequest,
    signal?: AbortSignal,
  ) => Promise<AdvisorResponse>;
}

const CONFIDENCE_STYLES: Record<string, string> = {
  high: "border-emerald-700/60 bg-emerald-950/40 text-emerald-300",
  medium: "border-amber-700/60 bg-amber-950/40 text-amber-300",
  low: "border-rose-700/60 bg-rose-950/40 text-rose-300",
};

const AVAILABILITY_STYLES: Record<string, string> = {
  available: "text-emerald-300",
  partial: "text-amber-300",
  unavailable: "text-rose-300",
};

export default function ClimateAdvisorPanel({
  title = "Climate Intelligence Advisor",
  subtitle = "Evidence-grounded synthesis across Track B ΔLST, live gridded feeds, and CMIP6 scenarios.",
  context,
  variant = "editorial",
  placeholder = "Ask about surface heat drivers, live conditions, CMIP6 scenarios, or adaptation caveats...",
  onQueryOverride,
}: ClimateAdvisorPanelProps) {
  const [queryText, setQueryText] = useState("");
  const queryInputId = useId();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<AdvisorResponse | null>(null);
  const [lastSubmittedQuery, setLastSubmittedQuery] = useState<string>("");
  const [evidenceExpanded, setEvidenceExpanded] = useState(false);
  const [limitationsExpanded, setLimitationsExpanded] = useState(
    variant === "editorial",
  );

  const abortRef = useRef<AbortController | null>(null);
  const prevContextKeyRef = useRef<string>(context.contextKey);

  // Clear stale responses when the user selects a different H3 cell, locality, or scenario
  useEffect(() => {
    if (prevContextKeyRef.current !== context.contextKey) {
      prevContextKeyRef.current = context.contextKey;
      abortRef.current?.abort();
      setResponse(null);
      setError(null);
      setLoading(false);
      setEvidenceExpanded(false);
    }
  }, [context.contextKey]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const submitQuery = useCallback(
    async (textToSubmit: string) => {
      const trimmed = textToSubmit.trim();
      if (!trimmed) return;

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setLoading(true);
      setError(null);
      setLastSubmittedQuery(trimmed);

      const payload: AdvisorQueryRequest = {
        ...context.requestContext,
        query_text: trimmed,
      };

      try {
        const result = onQueryOverride
          ? await onQueryOverride(payload, controller.signal)
          : await queryClimateAdvisor(payload, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setResponse(result);
        }
      } catch (err: unknown) {
        if (controller.signal.aborted) return;
        if (err instanceof BackendApiError) {
          setError(err.detail || err.message);
        } else if (err instanceof Error) {
          setError(err.message);
        } else {
          setError("Unable to reach the Climate Advisor service.");
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    [context.requestContext, onQueryOverride],
  );

  const handleSubmit = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      void submitQuery(queryText);
    },
    [queryText, submitQuery],
  );

  const analysis = useMemo(() => resolveGroundedAnalysis(response), [response]);
  const groupedEvidence = useMemo(
    () => (analysis ? groupAdvisorEvidence(analysis.evidence_used) : []),
    [analysis],
  );
  const unavailableEvidenceCount = useMemo(
    () =>
      analysis
        ? analysis.evidence_used.filter((e) => e.availability === "unavailable")
            .length
        : 0,
    [analysis],
  );

  const isCompact = variant === "compact";

  return (
    <section
      aria-label={title}
      className={
        isCompact
          ? "space-y-3"
          : "rounded border border-slate-800/90 bg-[#0D131E] p-5 sm:p-6"
      }
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-1.5">
            <Sparkles size={13} className="text-amber-300/80" />
            <h3
              className={
                isCompact
                  ? "text-xs font-semibold uppercase tracking-wider text-slate-200"
                  : "text-sm font-semibold uppercase tracking-wider text-slate-200"
              }
            >
              {title}
            </h3>
          </div>
          {!isCompact ? (
            <p className="mt-1 text-xs leading-5 text-slate-400">{subtitle}</p>
          ) : null}
        </div>
        <span className="rounded border border-slate-800 bg-[#0B111A] px-2 py-0.5 font-mono text-[10px] text-slate-400">
          {context.contextSummary}
        </span>
      </div>

      {/* Optional spatial-scope disclosure */}
      {context.scopeNote ? (
        <p className="border-l-2 border-slate-700 pl-2.5 text-[11px] leading-4 text-slate-400">
          {context.scopeNote}
        </p>
      ) : null}

      {/* Query Form */}
      <form onSubmit={handleSubmit} className="space-y-2">
        <div className="flex items-stretch gap-2">
          <input
            id={queryInputId}
            name="advisor_query"
            type="text"
            value={queryText}
            onChange={(e) => setQueryText(e.target.value)}
            placeholder={placeholder}
            disabled={loading}
            aria-label="Ask the Climate Advisor"
            className="min-w-0 flex-1 rounded border border-slate-800 bg-[#090E16] px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-slate-600 focus:outline-none disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={loading || !queryText.trim()}
            className="inline-flex shrink-0 items-center gap-1.5 rounded bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-950 transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            {loading ? (
              <Loader2 size={13} className="animate-spin" />
            ) : (
              <Send size={13} />
            )}
            <span>{loading ? "Analysing" : "Ask"}</span>
          </button>
        </div>

        {/* Contextual suggested analytical prompts */}
        {context.suggestedQuestions.length > 0 && !response && !loading ? (
          <div className="flex flex-wrap gap-1.5 pt-0.5">
            {context.suggestedQuestions.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => {
                  setQueryText(q);
                  void submitQuery(q);
                }}
                className="rounded border border-slate-800/90 bg-[#0B111A] px-2.5 py-1 text-left text-[11px] text-slate-300 transition-colors hover:border-slate-600 hover:text-slate-100"
              >
                {q}
              </button>
            ))}
          </div>
        ) : null}
      </form>

      {/* Loading state */}
      {loading ? (
        <div
          role="status"
          className="flex items-center gap-2 rounded border border-slate-800/80 bg-[#0B111A] px-3 py-2.5 text-xs text-slate-300"
        >
          <Loader2 size={14} className="animate-spin text-amber-300" />
          <span>
            Gathering structured Bengaluru evidence and synthesizing grounded
            analysis...
          </span>
        </div>
      ) : null}

      {/* Error state */}
      {error && !loading ? (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded border border-rose-900/60 bg-rose-950/25 px-3 py-2.5 text-xs text-rose-200"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle size={14} className="mt-0.5 shrink-0 text-rose-400" />
            <div>
              <p className="font-medium text-rose-100">
                Advisor analysis unavailable
              </p>
              <p className="mt-0.5 text-[11px] text-rose-200/80">{error}</p>
            </div>
          </div>
          {lastSubmittedQuery ? (
            <button
              type="button"
              onClick={() => void submitQuery(lastSubmittedQuery)}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-rose-800/70 px-2 py-1 text-[11px] font-medium text-rose-100 hover:bg-rose-900/40"
            >
              <RotateCcw size={11} />
              Retry
            </button>
          ) : null}
        </div>
      ) : null}

      {/* Structured Grounded Response */}
      {analysis && !loading ? (
        <div className="divide-y divide-slate-800/80 rounded border border-slate-800/90 bg-[#0B111A]">
          {/* 1. Answer */}
          <div className="p-3.5 sm:p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Answer
              </span>
              <div className="flex flex-wrap items-center gap-1.5">
                <span
                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${CONFIDENCE_STYLES[analysis.confidence_level] ?? "border-slate-700 text-slate-300"}`}
                >
                  {analysis.confidence_level} confidence
                </span>
                <span className="font-mono text-[10px] text-slate-500">
                  {analysis.reasoning_source}
                </span>
              </div>
            </div>
            <p className="mt-2 whitespace-pre-line text-xs leading-5 text-slate-100 sm:text-[13px] sm:leading-6">
              {analysis.direct_answer}
            </p>
            {analysis.confidence_rationale ? (
              <p className="mt-2 text-[11px] leading-4 text-slate-500">
                {analysis.confidence_rationale}
              </p>
            ) : null}
          </div>

          {/* 2. Key Findings */}
          {analysis.key_findings.length > 0 ? (
            <div className="p-3.5 sm:p-4">
              <h4 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Key Findings
              </h4>
              <ul className="mt-2 space-y-1.5 text-xs leading-5 text-slate-200">
                {analysis.key_findings.map((finding, idx) => (
                  <li key={`${idx}-${finding.slice(0, 24)}`} className="flex gap-2">
                    <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-500" />
                    <span>{finding}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {/* 3. Supporting Evidence (Expandable) */}
          <div className="p-3.5 sm:p-4">
            <button
              type="button"
              onClick={() => setEvidenceExpanded((prev) => !prev)}
              aria-expanded={evidenceExpanded}
              className="flex w-full items-center justify-between gap-2 text-left"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Supporting Evidence ({analysis.evidence_used.length})
                </span>
                {unavailableEvidenceCount > 0 ? (
                  <span className="font-mono text-[10px] text-rose-300">
                    {unavailableEvidenceCount} unavailable
                  </span>
                ) : null}
              </div>
              <span className="inline-flex items-center gap-1 text-[11px] text-slate-400">
                {evidenceExpanded ? "Hide" : "Inspect"}
                {evidenceExpanded ? (
                  <ChevronDown size={13} />
                ) : (
                  <ChevronRight size={13} />
                )}
              </span>
            </button>

            {/* Category summary strip always visible */}
            {groupedEvidence.length > 0 ? (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {groupedEvidence.map(({ category, items }) => {
                  const meta = ADVISOR_EVIDENCE_CATEGORY_META[category];
                  return (
                    <span
                      key={category}
                      className="rounded border border-slate-800 bg-[#0F1622] px-2 py-0.5 font-mono text-[10px] text-slate-300"
                    >
                      <span className={meta.accentClass}>{meta.shortLabel}</span>{" "}
                      · {items.length}
                    </span>
                  );
                })}
              </div>
            ) : (
              <p className="mt-2 text-xs text-slate-400">
                No structured quantitative evidence was returned for this query
                scope.
              </p>
            )}

            {/* Expanded category-grouped evidence details */}
            {evidenceExpanded && groupedEvidence.length > 0 ? (
              <div className="mt-3 space-y-3">
                {groupedEvidence.map(({ category, items }) => {
                  const meta = ADVISOR_EVIDENCE_CATEGORY_META[category];
                  return (
                    <div
                      key={category}
                      className="rounded border border-slate-800/80 bg-[#090E16] p-2.5"
                    >
                      <p
                        className={`font-mono text-[10px] font-semibold uppercase tracking-wider ${meta.accentClass}`}
                      >
                        {meta.label}
                      </p>
                      <div className="mt-2 divide-y divide-slate-800/60">
                        {items.map((item, idx) => (
                          <div
                            key={`${category}-${idx}-${item.label}`}
                            className="py-2 first:pt-0 last:pb-0"
                          >
                            <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
                              <span className="font-medium text-slate-200">
                                {item.label}
                              </span>
                              <span className="font-mono tabular-nums text-slate-100">
                                {item.value}
                                {item.unit ? ` ${item.unit}` : ""}
                              </span>
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] text-slate-500">
                              <span
                                className={`font-mono uppercase ${AVAILABILITY_STYLES[item.availability] ?? "text-slate-400"}`}
                              >
                                {item.availability}
                              </span>
                              <span>· {item.source}</span>
                              <span>· {item.spatial_resolution}</span>
                              {item.temporal_coverage ? (
                                <span>· {item.temporal_coverage}</span>
                              ) : null}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : null}
          </div>

          {/* 4. Adaptation Considerations */}
          {analysis.adaptation_considerations.length > 0 ? (
            <div className="p-3.5 sm:p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h4 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Adaptation Considerations
                </h4>
                <span className="font-mono text-[10px] text-amber-300/80">
                  Unquantified · Requires Local Engineering Study
                </span>
              </div>
              <div className="mt-2.5 space-y-2.5">
                {analysis.adaptation_considerations.map((item, idx) => (
                  <div
                    key={`${idx}-${item.intervention}`}
                    className="border-l-2 border-slate-700 pl-3 text-xs"
                  >
                    <p className="font-medium text-slate-100">
                      {item.intervention}
                    </p>
                    <p className="mt-0.5 leading-5 text-slate-300">
                      {item.rationale}
                    </p>
                    <p className="mt-1 text-[11px] text-slate-400">
                      <span className="text-slate-500">Basis:</span>{" "}
                      {item.evidence_basis}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      <span className="text-amber-300/80">Caveat:</span>{" "}
                      {item.caveat}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {/* 4b. Missing Information & Suggested Next Investigations (Stage 9) */}
          {(analysis.missing_information && analysis.missing_information.length > 0) ||
          (analysis.suggested_next_investigations &&
            analysis.suggested_next_investigations.length > 0) ? (
            <div className="space-y-2.5 p-3.5 sm:p-4">
              {analysis.missing_information && analysis.missing_information.length > 0 ? (
                <div>
                  <h4 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-rose-300/80">
                    Missing Information Before Decision
                  </h4>
                  <ul className="mt-1.5 space-y-1 text-[11px] leading-4 text-slate-300">
                    {analysis.missing_information.map((m, idx) => (
                      <li key={`${idx}-${m.slice(0, 18)}`} className="flex gap-2">
                        <span className="text-rose-400/70">•</span>
                        <span>{m}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {analysis.suggested_next_investigations &&
              analysis.suggested_next_investigations.length > 0 ? (
                <div>
                  <h4 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-sky-300/80">
                    Suggested Next Investigations
                  </h4>
                  <ul className="mt-1.5 space-y-1 text-[11px] leading-4 text-slate-300">
                    {analysis.suggested_next_investigations.map((s, idx) => (
                      <li key={`${idx}-${s.slice(0, 18)}`} className="flex gap-2">
                        <span className="text-sky-400/70">→</span>
                        <span>{s}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {analysis.evidence_epistemic_note ? (
                <p className="border-t border-slate-800/70 pt-2 text-[10px] leading-4 text-slate-500">
                  {analysis.evidence_epistemic_note}
                </p>
              ) : null}
            </div>
          ) : null}

          {/* 5. Limitations & Sources */}
          {analysis.limitations_and_gaps.length > 0 ||
          analysis.citations.length > 0 ? (
            <div className="p-3.5 sm:p-4">
              <button
                type="button"
                onClick={() => setLimitationsExpanded((prev) => !prev)}
                aria-expanded={limitationsExpanded}
                className="flex w-full items-center justify-between gap-2 text-left"
              >
                <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Limitations & Sources ({analysis.limitations_and_gaps.length}{" "}
                  notes · {analysis.citations.length} refs)
                </span>
                <span className="inline-flex items-center gap-1 text-[11px] text-slate-400">
                  {limitationsExpanded ? "Hide" : "Show"}
                  {limitationsExpanded ? (
                    <ChevronDown size={13} />
                  ) : (
                    <ChevronRight size={13} />
                  )}
                </span>
              </button>

              {limitationsExpanded ? (
                <div className="mt-3 space-y-3">
                  {analysis.limitations_and_gaps.length > 0 ? (
                    <ul className="space-y-1 text-[11px] leading-4 text-slate-400">
                      {analysis.limitations_and_gaps.map((lim, idx) => (
                        <li
                          key={`${idx}-${lim.slice(0, 20)}`}
                          className="flex gap-2"
                        >
                          <span className="text-slate-600">—</span>
                          <span>{lim}</span>
                        </li>
                      ))}
                    </ul>
                  ) : null}

                  {analysis.citations.length > 0 ? (
                    <div className="border-t border-slate-800/70 pt-2.5">
                      <p className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
                        Provenance & References
                      </p>
                      <ul className="mt-1.5 space-y-1 text-[11px] text-slate-400">
                        {analysis.citations.map((cit, idx) => (
                          <li
                            key={`${idx}-${cit.title}`}
                            className="flex flex-wrap items-baseline gap-x-1.5"
                          >
                            <span className="font-mono text-[10px] text-slate-500">
                              [
                              {cit.source_type === "structured_evidence"
                                ? "Data"
                                : "Ref"}
                              ]
                            </span>
                            {cit.url ? (
                              <a
                                href={cit.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 text-slate-300 underline decoration-slate-700 underline-offset-2 hover:text-slate-100"
                              >
                                <span>{cit.title}</span>
                                <ExternalLink size={10} />
                              </a>
                            ) : (
                              <span className="text-slate-300">{cit.title}</span>
                            )}
                            <span className="text-slate-500">
                              — {cit.publisher}
                              {cit.year ? ` (${cit.year})` : ""}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {/* 6. Follow-up prompts retaining bound ward/cell context */}
          {(context.followUpQuestions ?? context.suggestedQuestions).length > 0 && !loading ? (
            <div className="p-3.5 sm:p-4">
              <p className="font-mono text-[10px] uppercase tracking-wider text-slate-500">
                Follow-up Questions (Retains Active Context)
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {(context.followUpQuestions ?? context.suggestedQuestions)
                  .filter((q) => q !== lastSubmittedQuery)
                  .slice(0, 3)
                  .map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => {
                        setQueryText(q);
                        void submitQuery(q);
                      }}
                      className="rounded border border-slate-800/90 bg-[#0B111A] px-2.5 py-1 text-left text-[11px] text-slate-300 transition-colors hover:border-slate-600 hover:text-slate-100"
                    >
                      {q}
                    </button>
                  ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
