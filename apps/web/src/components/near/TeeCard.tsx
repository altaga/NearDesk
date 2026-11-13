"use client";

import React, { useEffect, useState } from "react";
import { ShieldCheck, ShieldAlert, RefreshCw, ChevronDown, ChevronRight, Cpu } from "lucide-react";
import { authedFetch } from "../../lib/api";

type Tier = "light" | "smart" | "heavy";
const TIERS: Tier[] = ["light", "smart", "heavy"];

interface Check {
  name: string;
  ok: boolean;
  detail?: string;
}
interface Verdict {
  tier: Tier;
  model: string;
  verified: boolean;
  confidential: boolean;
  checks: Check[];
  gpus?: { count: number; arch?: string };
  measurements?: { model?: Record<string, string> };
  trust?: { tdx: string; gpu: string; note: string };
  nonce?: string;
  at: number;
}
interface UsageEvent {
  t: number;
  summary: string;
  model?: string | null;
  tokens?: number;
  cost_usd?: number | null;
  ms: number | null;
}

const LABEL: Record<string, string> = {
  report_fetched: "Attestation report received",
  nonce_echoed_by_gateway: "Fresh nonce echoed by the gateway (not a replay)",
  nonce_echoed_by_model: "Fresh nonce echoed by the model enclave",
  gateway_quote_is_tdx: "Gateway runs in an Intel TDX confidential VM",
  model_quote_is_tdx: "Model runs in an Intel TDX confidential VM",
  gateway_report_data_binds_signing_key_and_nonce: "Gateway signing key bound to this request",
  model_report_data_binds_signing_key_and_nonce: "Model signing key bound to this request",
  gateway_quote_signature_verified: "Gateway quote signed by Intel hardware",
  model_quote_signature_verified: "Model quote signed by Intel hardware",
  gpu_evidence_present: "NVIDIA GPU evidence present",
  gpu_evidence_carries_our_nonce: "GPU evidence carries our nonce",
  gpu_attestation_verified_by_nvidia: "NVIDIA attestation service approves the GPUs",
  every_gpu_token_verifies: "Every GPU token verifies against NVIDIA's keys",
  model_runs_in_a_tee: "Model runs in a confidential environment",
};

const TIER_NAME: Record<Tier, string> = { light: "Light", smart: "Smart", heavy: "Heavy" };

/** Which model answers for each tier, and a live check that it really runs in a confidential environment. */
export const TeeCard: React.FC = () => {
  const [verdicts, setVerdicts] = useState<Partial<Record<Tier, Verdict>>>({});
  const [busy, setBusy] = useState<Partial<Record<Tier, boolean>>>({});
  const [open, setOpen] = useState<Tier | null>(null);
  const [usage, setUsage] = useState<UsageEvent | null>(null);

  const verify = async (tier: Tier) => {
    setBusy((b) => ({ ...b, [tier]: true }));
    try {
      const res = await authedFetch(`/v1/near/attestation?tier=${tier}`, { cache: "no-store" });
      if (res.ok) {
        const v = await res.json();
        setVerdicts((cur) => ({ ...cur, [tier]: { ...v, tier, at: Date.now() } }));
      }
    } catch {
      /* the card keeps its last result */
    }
    setBusy((b) => ({ ...b, [tier]: false }));
  };

  const loadUsage = async () => {
    try {
      const res = await authedFetch("/v1/ops/events?kind=chat&limit=30", { cache: "no-store" });
      if (!res.ok) return;
      const events: UsageEvent[] = (await res.json()).events;
      setUsage(events.find((e) => e.model && e.cost_usd) || null);
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    loadUsage();
  }, []);

  const verifyAll = async () => {
    await Promise.all(TIERS.map(verify));
    loadUsage();
  };

  return (
    <div data-testid="tee-card" className="bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3 text-xs font-mono">
      <div className="flex items-center justify-between border-b border-[#1A1D24] pb-2.5">
        <div className="flex items-center gap-2 text-[#EDEDEF] font-semibold uppercase tracking-wider text-[11px]">
          <ShieldCheck className="w-3.5 h-3.5 text-[#00EC97]" />
          Confidential AI (TEE)
        </div>
        <button onClick={verifyAll} className="flex items-center gap-1.5 px-2.5 py-1 border border-[#1E222A] rounded text-[#EDEDEF] hover:border-[#00EC97]/40">
          <RefreshCw className={`w-3 h-3 ${Object.values(busy).some(Boolean) ? "animate-spin" : ""}`} /> Verify now
        </button>
      </div>

      <p className="text-[11px] text-[#7E8492] leading-relaxed">
        Each tier is answered by a model that runs inside a protected environment (Intel TDX with NVIDIA confidential GPUs). Verifying asks for a fresh
        proof bound to a random nonce and checks it here: the hardware signature, the GPU attestation and that the proof belongs to this request.
      </p>

      {TIERS.map((tier) => {
        const v = verdicts[tier];
        const failed = v ? v.checks.filter((c) => !c.ok) : [];
        return (
          <div key={tier} data-testid={`tee-${tier}`} className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-[#EDEDEF] font-semibold">{TIER_NAME[tier]}</span>
                <span className="text-[#7E8492] truncate">{v?.model || "—"}</span>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {v &&
                  (v.confidential ? (
                    <span className="flex items-center gap-1 text-[#00EC97]"><ShieldCheck className="w-3 h-3" /> Verified confidential</span>
                  ) : (
                    <span className="flex items-center gap-1 text-amber-300"><ShieldAlert className="w-3 h-3" /> Not confidential</span>
                  ))}
                <button onClick={() => verify(tier)} disabled={busy[tier]} className="px-2 py-0.5 border border-[#1E222A] rounded text-[#9CA3AF] hover:text-[#EDEDEF] disabled:opacity-40">
                  {busy[tier] ? "Checking..." : v ? "Re-check" : "Verify"}
                </button>
              </div>
            </div>
            {v && (
              <>
                <button onClick={() => setOpen(open === tier ? null : tier)} className="flex items-center gap-1 text-[#7E8492] hover:text-[#EDEDEF] text-[10px] self-start">
                  {open === tier ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                  {v.checks.length - failed.length} of {v.checks.length} checks pass
                  {v.gpus?.count ? ` · ${v.gpus.count} GPUs${v.gpus.arch ? ` (${v.gpus.arch})` : ""}` : ""} · checked {new Date(v.at).toLocaleTimeString()}
                </button>
                {open === tier && (
                  <div className="flex flex-col gap-0.5 text-[10px]">
                    {v.checks.map((c) => (
                      <div key={c.name} className={`flex gap-2 ${c.ok ? "text-[#9CA3AF]" : "text-amber-300"}`}>
                        <span>{c.ok ? "✓" : "✗"}</span>
                        <span>{LABEL[c.name] || c.name}{!c.ok && c.detail ? ` — ${c.detail}` : ""}</span>
                      </div>
                    ))}
                    {v.measurements?.model?.mrtd && <div className="text-[#555C6E] break-all pt-1">Enclave measurement (MRTD): {v.measurements.model.mrtd.slice(0, 48)}…</div>}
                    {v.trust && <div className="text-[#555C6E] pt-1">{v.trust.note}</div>}
                  </div>
                )}
              </>
            )}
          </div>
        );
      })}

      <div data-testid="tee-usage" className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-1">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-[#525866]"><Cpu className="w-3 h-3" /> Latest metered AI call</div>
        {usage ? (
          <div className="text-[#9CA3AF]">
            {usage.model} · {usage.tokens} tokens · ${usage.cost_usd?.toFixed(4)}
            {usage.ms != null ? ` · ${(usage.ms / 1000).toFixed(1)} s` : ""} · {new Date(usage.t * 1000).toLocaleTimeString()}
          </div>
        ) : (
          <div className="text-[#555C6E]">No cloud call yet in this session. Ask Nova something and it shows up here with its real cost.</div>
        )}
      </div>
    </div>
  );
};
