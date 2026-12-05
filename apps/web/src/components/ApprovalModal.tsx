"use client";

import React, { useState } from "react";
import { Check, X, ShieldAlert } from "lucide-react";
import { ApprovalRequest } from "../lib/types";
import { resolveApproval } from "../lib/api";
import { approvalOutcome, approvalOutcomeText } from "../lib/approvalResult";

interface ApprovalModalProps {
  isOpen: boolean;
  onClose: () => void;
  requests: ApprovalRequest[];
  onRefresh: () => void;
}

export const ApprovalModal: React.FC<ApprovalModalProps> = ({
  isOpen,
  onClose,
  requests,
  onRefresh,
}) => {
  const [results, setResults] = useState<ApprovalRequest[]>([]);

  if (!isOpen) return null;

  const handleResolve = async (id: string, approved: boolean) => {
    const resolved = await resolveApproval(id, approved);
    if (resolved) setResults((prev) => [resolved, ...prev].slice(0, 5));
    onRefresh();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="approval-modal-title"
      className="fixed inset-0 bg-black/75 backdrop-blur-md z-50 flex items-center justify-center p-4"
    >
      <div className="bg-[#101216] border border-[#1E222A] rounded-lg max-w-xl w-full p-5 flex flex-col gap-4 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#1A1D24] pb-3">
          <div className="flex items-center gap-2.5">
            <ShieldAlert className="w-4 h-4 text-amber-400" />
            <div>
              <h3 id="approval-modal-title" className="text-xs font-semibold text-[#EDEDEF]">
                Approval Gate
              </h3>
              <p className="text-[11px] text-[#7E8492]">
                Review the evidence below. Approve and reject take the same effort—do not rubber-stamp.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            aria-label="Close approval queue"
            className="text-[#6B7280] hover:text-[#EDEDEF] p-1 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Request List */}
        <div className="flex flex-col gap-2.5 max-h-[60vh] overflow-y-auto pr-0.5">
          {requests.length === 0 ? (
            <div className="text-center py-8 text-xs text-[#6B7280] font-mono">
              Queue clear. No pending approval requests.
            </div>
          ) : (
            requests.map((req) => (
              <div
                key={req.id}
                className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-2"
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-[9px] font-mono uppercase bg-[#20150A] text-amber-300 border border-amber-500/20 px-1.5 py-0.5 rounded font-medium">
                      {req.risk_level} Risk
                    </span>
                    <span className="text-xs font-semibold text-[#EDEDEF]">
                      {req.title}
                    </span>
                  </div>
                  <span className="text-[10px] font-mono text-[#6B7280]">
                    {new Date(req.created_at * 1000).toLocaleTimeString()}
                  </span>
                </div>

                <p className="text-[11px] text-[#9CA3AF] leading-relaxed">
                  {req.description}
                </p>

                <p className="text-[10px] uppercase tracking-wider text-[#555C6E]">Evidence (source payload)</p>
                <div className="bg-[#0E1015] border border-[#16181F] rounded p-2 text-[10px] font-mono text-[#7E8492] overflow-x-auto max-h-64">
                  {req.action_type === "file_patch" && typeof req.payload?.diff === "string" ? (
                    <pre data-testid="patch-diff" className="whitespace-pre-wrap">
                      {String(req.payload.diff).split(String.fromCharCode(10)).map((line: string, i: number) => (
                        <div
                          key={i}
                          className={
                            line.startsWith("+") && !line.startsWith("+++")
                              ? "text-emerald-400"
                              : line.startsWith("-") && !line.startsWith("---")
                              ? "text-red-400"
                              : line.startsWith("@@")
                              ? "text-sky-400"
                              : undefined
                          }
                        >
                          {line || " "}
                        </div>
                      ))}
                    </pre>
                  ) : (
                    <pre>{JSON.stringify(req.payload, null, 2)}</pre>
                  )}
                </div>

                {/* Equal-friction HITL actions (EU AI Act Art. 14 pattern) */}
                <div className="grid grid-cols-2 gap-2 pt-1 border-t border-[#16181F]">
                  <button
                    onClick={() => handleResolve(req.id, false)}
                    className="flex items-center justify-center gap-1.5 min-h-11 px-3 py-2 text-[11px] font-semibold text-red-300 bg-[#1A0F11] border border-red-500/30 rounded hover:bg-[#251215] transition-colors"
                  >
                    <X className="w-3.5 h-3.5" /> Reject
                  </button>
                  <button
                    onClick={() => handleResolve(req.id, true)}
                    className="flex items-center justify-center gap-1.5 min-h-11 px-3 py-2 text-[11px] font-semibold text-[#08090B] bg-[#00EC97] hover:bg-[#00FFA3] rounded transition-colors"
                  >
                    <Check className="w-3.5 h-3.5" /> Approve
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        {results.length > 0 && (
          <div className="flex flex-col gap-2 border-t border-[#1A1D24] pt-3" aria-label="Recent results">
            <span className="text-[10px] uppercase tracking-wider text-[#6B7280]">Result</span>
            {results.map((r) => {
              const o = approvalOutcome(r);
              return (
                <div key={r.id} className="bg-[#090A0D] border border-[#1A1D24] rounded p-2.5 font-mono text-[11px]">
                  <div className="text-[#B4BAC7] break-all">{o.command || r.title}</div>
                  <div className={o.rejected || o.blocked || (o.exitCode ?? 0) !== 0 ? "text-amber-400" : "text-[#00EC97]"}>
                    {o.rejected ? "Rejected, not run" : o.blocked ? "Blocked by policy" : `Exit ${o.exitCode ?? "?"}`}
                  </div>
                  {approvalOutcomeText(r) && !o.rejected && (
                    <pre className="mt-1 whitespace-pre-wrap text-[#7E8492] max-h-40 overflow-y-auto">{o.output || "(no output)"}</pre>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
