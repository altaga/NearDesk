"use client";

import React, { useState, useEffect } from "react";
import { ShieldCheck, AlertTriangle } from "lucide-react";
import { fetchFencing } from "../lib/api";
import { KeyFencingStatus } from "../lib/types";

/** The access keys the board's accounts really have on chain, and what each could do. */
export const AgentFencingCard: React.FC = () => {
  const [report, setReport] = useState<KeyFencingStatus | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    fetchFencing().then((data) => {
      if (data) setReport(data);
      else setFailed(true);
    });
  }, []);

  return (
    <div className="bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3">
      <div className="flex items-center justify-between border-b border-[#1A1D24] pb-2.5">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-3.5 h-3.5 text-[#00EC97]" />
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-[#EDEDEF]">Account Access Keys (on chain)</h2>
        </div>
        <span className="text-[10px] font-mono text-[#7E8492]">{report?.network === "mainnet" ? "mainnet" : ""}</span>
      </div>

      <p className="text-[11px] text-[#7E8492] leading-relaxed">
        A FullAccess key can move every token of its account and delete it. A FunctionCall key can only call named methods of one contract. This is what the chain says
        right now, not a promise.
      </p>

      {failed && <div className="text-[11px] text-red-400">The chain could not be read right now.</div>}

      {report?.accounts.map((a) => (
        <div key={a.account_id} className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-2 text-[10px] font-mono" data-testid="fencing-account">
          <div className="flex items-center justify-between">
            <span className="text-[#EDEDEF] uppercase tracking-wider">{a.role}</span>
            <span className="text-[#6B7280] break-all text-right max-w-[60%]">{a.account_id}</span>
          </div>
          {!a.reachable && <div className="text-amber-300">The chain could not be reached for this account.</div>}
          {a.reachable && a.exists === false && <div className="text-[#7E8492]">The account does not exist on chain yet (no funds were ever sent to it).</div>}
          {a.keys.map((k) => (
            <div key={k.public_key} className="flex flex-col gap-0.5 border-t border-[#16181F] pt-1.5">
              <div className="flex items-center gap-1.5">
                {k.kind === "full_access" ? (
                  <span className="flex items-center gap-1 text-amber-300"><AlertTriangle className="w-2.5 h-2.5" /> FullAccess</span>
                ) : (
                  <span className="text-[#00EC97]">FunctionCall</span>
                )}
                <span className="text-[#6B7280] truncate">{k.public_key}</span>
              </div>
              {k.kind === "function_call" && (
                <div className="text-[#7E8492]">
                  {k.receiver_id} · {k.method_names?.length ? k.method_names.join(", ") : "any method"} · allowance {k.allowance_near ?? "unlimited"} NEAR
                </div>
              )}
              {k.kind === "full_access" && <div className="text-[#7E8492]">Can transfer all funds and delete the account.</div>}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
};
