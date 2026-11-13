"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ArrowRightLeft, ExternalLink, Check, Circle, Loader2, X } from "lucide-react";
import { authedFetch } from "../../lib/api";

interface Swap {
  id: string;
  title: string;
  approval: "pending" | "approved" | "rejected";
  created_at: number;
  asset_in?: string;
  asset_out?: string;
  amount_in?: string;
  expected_out?: string;
  min_out?: string;
  recipient?: string;
  execution: { status?: string; code?: string; output?: string; tx_hash?: string; explorer_url?: string; notice?: string };
  deposit_address?: string;
  settlement?: { status?: string; amount_out?: string; destination_tx?: string[] } | null;
}

const FINAL = new Set(["SUCCESS", "REFUNDED", "FAILED"]);

type StepState = "done" | "active" | "todo" | "stopped";

function stepsFor(s: Swap): Array<{ label: string; detail?: string; state: StepState; link?: string }> {
  const approved = s.approval === "approved";
  const stoppedBy = s.execution.status === "not_executed" ? s.execution.output : undefined;
  const sent = s.execution.status === "submitted";
  const st = s.settlement?.status;
  const settled = st === "SUCCESS";
  const failed = st === "FAILED" || st === "REFUNDED";
  return [
    { label: "Quote", detail: `${s.amount_in ?? ""} ${s.asset_in ?? ""} → about ${s.expected_out ?? "?"} ${s.asset_out ?? ""}`, state: "done" },
    {
      label: "Your approval",
      detail: s.approval === "pending" ? "waiting for you" : s.approval === "rejected" ? "rejected: nothing moved" : "approved",
      state: s.approval === "pending" ? "active" : approved ? "done" : "stopped",
    },
    {
      label: "Deposit from the board wallet",
      detail: stoppedBy ?? (sent ? "sent" : approved ? "signing..." : undefined),
      state: stoppedBy ? "stopped" : sent ? "done" : approved ? "active" : "todo",
      link: s.execution.explorer_url,
    },
    {
      label: "Solver network",
      detail: st ? st.replace(/_/g, " ").toLowerCase() : sent ? "waiting for the first status" : undefined,
      state: !sent ? "todo" : settled || failed ? "done" : "active",
    },
    {
      label: settled ? "Settled" : st === "REFUNDED" ? "Refunded" : st === "FAILED" ? "Failed" : "Settlement",
      detail: settled ? `${s.settlement?.amount_out ?? ""} ${s.asset_out ?? ""} delivered to ${s.recipient ? s.recipient.slice(0, 14) + "…" : "the recipient"}` : undefined,
      state: settled ? "done" : failed ? "stopped" : "todo",
    },
  ];
}

/** Every swap this board was asked for, and how far each one got: quote, approval, deposit, solvers, settlement. */
export const SwapTracker: React.FC = () => {
  const [swaps, setSwaps] = useState<Swap[] | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await authedFetch("/v1/near/intents/swaps", { cache: "no-store" });
      if (!res.ok) return;
      const list: Swap[] = (await res.json()).swaps;
      const withStatus = await Promise.all(
        list.map(async (s) => {
          if (!s.deposit_address || s.execution.status !== "submitted") return s;
          try {
            const r = await authedFetch(`/v1/near/intents/swaps/${s.id}/status`, { cache: "no-store" });
            return r.ok ? ((await r.json()) as Swap) : s;
          } catch {
            return s;
          }
        })
      );
      setSwaps(withStatus);
    } catch {
      /* the next poll will try again */
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 6000);
    return () => clearInterval(t);
  }, [load]);

  return (
    <div data-testid="swap-tracker" className="bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3 text-xs font-mono">
      <div className="flex items-center gap-2 text-[#EDEDEF] font-semibold uppercase tracking-wider text-[11px] border-b border-[#1A1D24] pb-2.5">
        <ArrowRightLeft className="w-3.5 h-3.5 text-[#00EC97]" /> Swap progress
      </div>
      {swaps && swaps.length === 0 && <div className="text-[#555C6E]">No swaps yet. Ask Nova to prepare one: it shows up here, step by step, from quote to settlement.</div>}
      {swaps?.map((s) => (
        <div key={s.id} data-testid="swap-row" className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-2">
          <div className="text-[#EDEDEF]">{s.title}</div>
          <ol className="flex flex-col gap-1">
            {stepsFor(s).map((step) => (
              <li key={step.label} className="flex items-start gap-2">
                <span className="mt-0.5">
                  {step.state === "done" ? <Check className="w-3 h-3 text-[#00EC97]" /> : step.state === "active" ? <Loader2 className="w-3 h-3 text-amber-300 animate-spin" /> : step.state === "stopped" ? <X className="w-3 h-3 text-red-400" /> : <Circle className="w-3 h-3 text-[#3A404F]" />}
                </span>
                <span className={step.state === "todo" ? "text-[#555C6E]" : step.state === "stopped" ? "text-red-300" : "text-[#9CA3AF]"}>
                  {step.label}
                  {step.detail ? <span className="text-[#6B7280]"> — {step.detail}</span> : null}
                  {step.link ? (
                    <a href={step.link} target="_blank" rel="noreferrer" className="ml-1.5 inline-flex items-center gap-0.5 text-[#00EC97] hover:underline">
                      transaction <ExternalLink className="w-2.5 h-2.5" />
                    </a>
                  ) : null}
                </span>
              </li>
            ))}
          </ol>
          {s.settlement?.destination_tx?.length ? <div className="text-[10px] text-[#555C6E] break-all">Destination transaction: {s.settlement.destination_tx.join(", ")}</div> : null}
        </div>
      ))}
    </div>
  );
};
