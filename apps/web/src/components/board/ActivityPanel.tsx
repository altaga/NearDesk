"use client";

import React, { useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { authedFetch } from "../../lib/api";

interface OpsEvent {
  t: number;
  kind: string;
  summary: string;
  ok: boolean;
  ms: number | null;
  model?: string | null;
  tokens?: number;
  cost_usd?: number | null;
}

const duration = (ms: number) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

/** What this board did recently, with real timings, tokens and cost; failures stand out. */
export const ActivityPanel: React.FC = () => {
  const [events, setEvents] = useState<OpsEvent[] | null>(null);
  const [onlyFailures, setOnlyFailures] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const res = await authedFetch(`/v1/ops/events?limit=40${onlyFailures ? "&failures=true" : ""}`, { cache: "no-store" });
        if (alive && res.ok) setEvents((await res.json()).events);
      } catch {
        /* the next poll will try again */
      }
    };
    load();
    const t = setInterval(load, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [onlyFailures]);

  return (
    <div className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-2 min-h-0 max-h-72" data-testid="activity-panel">
      <div className="flex items-center justify-between text-[10px] text-[#7E8492] border-b border-[#16181F] pb-1.5">
        <span className="uppercase tracking-wider flex items-center gap-1.5">
          <Activity className="w-3 h-3 text-[#00EC97]" /> Recent activity
        </span>
        <label className="flex items-center gap-1 cursor-pointer">
          <input type="checkbox" checked={onlyFailures} onChange={(e) => setOnlyFailures(e.target.checked)} /> failures only
        </label>
      </div>
      <div className="overflow-y-auto flex flex-col gap-0.5 text-[11px] font-mono">
        {events && events.length === 0 && <div className="text-[#555C6E] py-2">Nothing yet since the board started.</div>}
        {events?.map((e, i) => (
          <div key={`${e.t}-${i}`} className="flex items-center gap-2 py-0.5 border-b border-[#14171E]">
            <span className="text-[#555C6E] w-14 shrink-0">
              {new Date(e.t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
            </span>
            <span className={`w-14 shrink-0 uppercase text-[9px] ${e.ok ? "text-[#00EC97]" : "text-red-400"}`}>{e.kind}</span>
            <span className={`flex-1 truncate ${e.ok ? "text-[#9CA3AF]" : "text-red-300"}`} title={e.summary}>
              {e.summary}
            </span>
            <span className="text-[#555C6E] shrink-0 text-[10px]">
              {e.ms != null ? duration(e.ms) : ""}
              {e.tokens ? ` · ${e.tokens} tok` : ""}
              {e.cost_usd ? ` · $${e.cost_usd.toFixed(4)}` : ""}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};
