"use client";

import React, { useEffect, useState } from "react";
import { ExternalLink, Loader2, ShieldCheck, Sparkles, X } from "lucide-react";
import { fetchApprovals, fetchSwapStatus, prepareIntentSwap, resolveApproval } from "../lib/api";
import { IntentPreparation } from "../lib/types";

interface Props {
  /** A quote the operator can turn into a swap (the card prepares it first). */
  request?: { asset_in: string; asset_out: string; amount_in: string; recipient?: string };
  /** A swap the agent already prepared: its approval is waiting, so the card opens straight on the terms. */
  prepared?: IntentPreparation;
  chainIn?: string;
  onChanged?: () => void;
}

type Phase = "idle" | "preparing" | "review" | "sending" | "submitted" | "rejected" | "failed" | "closed";

const STEPS = ["Quote", "Review", "Authorize", "Settle"];

const DEST_EXPLORERS: Record<string, string> = {
  sol: "https://solscan.io/tx/",
  eth: "https://etherscan.io/tx/",
  base: "https://basescan.org/tx/",
  arb: "https://arbiscan.io/tx/",
  btc: "https://mempool.space/tx/",
  near: "https://nearblocks.io/txns/",
};

/** 1Click statuses, in the words the operator cares about. */
const SETTLE_TEXT: Record<string, string> = {
  PENDING_DEPOSIT: "Waiting for the solvers to see the deposit",
  KNOWN_DEPOSIT_TX: "Deposit seen by the solvers",
  PROCESSING: "Solvers are executing the swap",
  SUCCESS: "Delivered",
  INCOMPLETE_DEPOSIT: "Deposit smaller than the quote: not executed",
  REFUNDED: "The swap could not be completed: refunded to the board",
  FAILED: "The swap failed",
};
const SETTLE_DONE = ["SUCCESS", "REFUNDED", "FAILED", "INCOMPLETE_DEPOSIT"];

/** Where the swap is, as the four stages the operator moves it through. */
const Stepper: React.FC<{ phase: Phase; delivered?: boolean }> = ({ phase, delivered }) => {
  const at = phase === "idle" || phase === "preparing" ? 0 : phase === "review" ? 1 : phase === "sending" ? 2 : phase === "submitted" ? (delivered ? 4 : 3) : -1;
  if (at < 0) return null;
  return (
    <div className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider">
      {STEPS.map((label, i) => (
        <React.Fragment key={label}>
          <span className={`px-1.5 py-0.5 rounded ${i < at ? "text-[#00EC97]" : i === at ? "bg-[#00EC97]/15 text-[#00EC97]" : "text-[#4C5261]"}`}>
            {i < at ? "✓ " : ""}{label}
          </span>
          {i < STEPS.length - 1 && <span className="text-[#2A2F3A]">→</span>}
        </React.Fragment>
      ))}
    </div>
  );
};

/**
 * A quote becomes a decision right in the chat: prepare (a fresh binding quote lands in the Approval Gate), review the
 * terms, authorize. The same approval the gate shows is the one resolved here, so nothing moves without the operator.
 */
export const SwapInline: React.FC<Props> = ({ request, prepared: initial, chainIn, onChanged }) => {
  const [phase, setPhase] = useState<Phase>(initial ? "review" : "idle");
  const [prepared, setPrepared] = useState<IntentPreparation | null>(initial ?? null);
  const [note, setNote] = useState<string>("");
  const [tx, setTx] = useState<{ hash?: string; url?: string }>({});
  const [settle, setSettle] = useState<{ status?: string; amount_out?: string; destination_tx?: string[] } | null>(null);
  const [waited, setWaited] = useState(0);

  const fromNear = initial ? true : chainIn === "near";

  // A prepared swap may have been decided already (in the Approval Gate, or before a reload): offer Authorize only while it waits.
  useEffect(() => {
    if (!initial) return;
    let alive = true;
    fetchApprovals().then((list) => {
      if (alive && !list.some((a) => a.id === initial.approval_id)) {
        setPhase("closed");
        setNote("This swap was already decided.");
      }
    });
    return () => {
      alive = false;
    };
  }, [initial]);

  const prepare = async () => {
    setPhase("preparing");
    setNote("");
    if (!request) return;
    const res = await prepareIntentSwap(request.asset_in, request.asset_out, request.amount_in, request.recipient);
    if (!res) {
      setPhase("failed");
      setNote("Could not prepare it (the quote may have expired). Ask for a new quote.");
      return;
    }
    setPrepared(res);
    setPhase("review");
    onChanged?.();
  };

  const decide = async (approved: boolean) => {
    if (!prepared) return;
    setPhase(approved ? "sending" : "rejected");
    const resolved = await resolveApproval(prepared.approval_id, approved);
    onChanged?.();
    if (!approved) {
      setNote("Rejected. Nothing was sent.");
      return;
    }
    const result = resolved?.payload?.execution_result as
      | { status?: string; ok?: boolean; tx_hash?: string; explorer_url?: string; output?: string }
      | undefined;
    if (!resolved) {
      setPhase("failed");
      setNote("The board did not answer. Check the Approval Gate before trying again.");
    } else if (result?.status === "submitted" && result.ok) {
      setPhase("submitted");
      setTx({ hash: result.tx_hash, url: result.explorer_url });
      setNote(result.output || "Deposit sent.");
    } else {
      setPhase("failed");
      setNote(result?.output || "The board did not execute it. Nothing was signed.");
    }
  };

  const intent = prepared?.intent;
  const chainOut = String((intent as unknown as { quote?: { chain_out?: string } } | undefined)?.quote?.chain_out || "").toLowerCase();

  // After the deposit is on chain, follow the swap until the solvers deliver (or give up on it).
  useEffect(() => {
    if (phase !== "submitted" || !prepared) return;
    let alive = true;
    const started = Date.now();
    const tick = async () => {
      const r = await fetchSwapStatus(prepared.approval_id);
      if (!alive) return;
      setWaited(Math.round((Date.now() - started) / 1000));
      if (r?.settlement) {
        setSettle(r.settlement);
        if (r.settlement.status && SETTLE_DONE.includes(r.settlement.status)) {
          clearInterval(timer);
          onChanged?.();
        }
      }
      if (Date.now() - started > 5 * 60 * 1000) clearInterval(timer);
    };
    const timer = setInterval(tick, 4000);
    tick();
    return () => {
      alive = false;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, prepared]);

  return (
    <div className="pl-1 mt-2 flex flex-col gap-2 max-w-xl" data-testid="swap-inline">
      <Stepper phase={phase} delivered={settle?.status === "SUCCESS"} />
      {phase === "failed" && !request ? (
        <div className="text-[11px] font-mono text-amber-300">{note} Ask Nova to prepare it again.</div>
      ) : null}
      {phase === "idle" || phase === "preparing" || (phase === "failed" && request) ? (
        <div className="flex items-center gap-3 flex-wrap">
          <button
            disabled={!fromNear || phase === "preparing" || !request}
            onClick={prepare}
            className="flex items-center gap-1.5 text-[11px] font-mono px-3 py-1.5 rounded border border-[#00EC97]/40 bg-[#00EC97]/10 text-[#00EC97] hover:bg-[#00EC97]/20 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {phase === "preparing" ? <Loader2 className="w-3 h-3 animate-spin" /> : <Sparkles className="w-3 h-3" />}
            {phase === "preparing" ? "Preparing..." : phase === "failed" ? "Try again" : "Execute this swap"}
          </button>
          <span className="text-[10px] font-mono text-[#6B7280]">
            {!fromNear
              ? "The board wallet can only start swaps from a NEAR token."
              : note || "You review the terms and authorize next; nothing moves before that."}
          </span>
        </div>
      ) : null}

      {intent && (phase === "review" || phase === "sending") && (
        <div className="rounded-lg border border-[#00EC97]/30 bg-[#0B0D11] overflow-hidden">
          <div className="flex items-center gap-2 px-3.5 py-2 border-b border-[#171A21] text-[11px] font-semibold text-[#EDEDEF]">
            <ShieldCheck className="w-3.5 h-3.5 text-[#00EC97]" /> Authorize this swap
            <span className="ml-auto text-[9px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-[#00EC97]/10 text-[#00EC97]">mainnet</span>
          </div>
          <div className="divide-y divide-[#171A21] text-xs">
            {[
              ["You pay", `${intent.amount_in} ${intent.asset_in}`],
              ["You receive (about)", `${intent.expected_out} ${intent.asset_out}`],
              ["Guaranteed minimum", `${intent.min_amount_out} ${intent.asset_out}`],
              ["Recipient", intent.recipient],
            ].map(([k, v]) => (
              <div key={k} className="flex items-baseline justify-between gap-6 px-3.5 py-2">
                <span className="text-[10px] uppercase tracking-wider text-[#6B7280] shrink-0">{k}</span>
                <span className="text-right text-[#EDEDEF] font-mono break-all text-[11px]">{v}</span>
              </div>
            ))}
          </div>
          <div className="flex items-center gap-2 px-3.5 py-2.5 border-t border-[#171A21] bg-[#0E1015]">
            <button
              onClick={() => decide(true)}
              disabled={phase === "sending"}
              className="flex items-center gap-1.5 text-[11px] font-mono px-3 py-1.5 rounded bg-[#00EC97] text-black hover:bg-[#00FFA3] disabled:opacity-60"
            >
              {phase === "sending" ? <Loader2 className="w-3 h-3 animate-spin" /> : <ShieldCheck className="w-3 h-3" />}
              {phase === "sending" ? "Signing with the board wallet..." : "Authorize"}
            </button>
            <button
              onClick={() => decide(false)}
              disabled={phase === "sending"}
              className="flex items-center gap-1 text-[11px] font-mono px-3 py-1.5 rounded border border-[#232833] text-[#9CA3AF] hover:text-[#EDEDEF] disabled:opacity-40"
            >
              <X className="w-3 h-3" /> Reject
            </button>
            <span className="text-[10px] font-mono text-[#6B7280] ml-auto">One approval, one swap.</span>
          </div>
        </div>
      )}

      {phase === "submitted" && (
        <div className="rounded-lg border border-[#00EC97]/30 bg-[#00EC97]/5 px-3.5 py-3 text-[11px] font-mono text-[#B4BAC7] flex flex-col gap-2" data-testid="swap-progress">
          <div className="flex items-center gap-2">
            <span className="text-[#00EC97]">✓</span>
            <span>Authorized. The deposit is on NEAR.</span>
            {tx.url && (
              <a href={tx.url} target="_blank" rel="noreferrer noopener" className="ml-auto flex items-center gap-1 text-[#00EC97] underline underline-offset-2">
                NEAR tx {tx.hash ? `${tx.hash.slice(0, 8)}…` : ""} <ExternalLink className="w-3 h-3" />
              </a>
            )}
          </div>
          {note && <div className="text-[10px] text-[#7E8492] pl-5">{note}</div>}
          <div className="flex items-center gap-2">
            {settle?.status === "SUCCESS" ? (
              <span className="text-[#00EC97]">✓</span>
            ) : settle?.status && SETTLE_DONE.includes(settle.status) ? (
              <span className="text-amber-300">!</span>
            ) : (
              <Loader2 className="w-3 h-3 animate-spin text-[#00EC97]" />
            )}
            <span className={settle?.status === "SUCCESS" ? "text-[#00EC97] font-semibold" : ""}>
              {settle?.status ? SETTLE_TEXT[settle.status] || settle.status.replace(/_/g, " ").toLowerCase() : "Waiting for the first status from the solvers"}
              {settle?.status === "SUCCESS" && settle.amount_out ? `: ${settle.amount_out} ${intent?.asset_out ?? ""}` : ""}
            </span>
            {!(settle?.status && SETTLE_DONE.includes(settle.status)) && <span className="ml-auto text-[#4C5261]">{waited}s</span>}
          </div>
          {(settle?.destination_tx || []).map((h) => (
            <a
              key={h}
              href={`${DEST_EXPLORERS[chainOut] || DEST_EXPLORERS.near}${h}`}
              target="_blank"
              rel="noreferrer noopener"
              className="flex items-center gap-1 text-[#00EC97] underline underline-offset-2 pl-5 w-fit"
            >
              {chainOut ? chainOut.toUpperCase() : "Destination"} tx {h.slice(0, 10)}… <ExternalLink className="w-3 h-3" />
            </a>
          ))}
          {intent?.recipient && <div className="text-[10px] text-[#6B7280] pl-5 break-all">Recipient: {intent.recipient}</div>}
        </div>
      )}

      {phase === "closed" && <div className="text-[11px] font-mono text-[#6B7280]">{note}</div>}
      {phase === "rejected" && <div className="text-[11px] font-mono text-[#9CA3AF]">{note}</div>}
    </div>
  );
};
