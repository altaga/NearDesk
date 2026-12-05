"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Wallet, Plus, RefreshCw } from "lucide-react";
import { fetchMyBudget, fetchAccountBudgets, setAccountBudget } from "../../lib/api";
import { AccountBudget, AccountBudgetSummary } from "../../lib/types";

const usd = (n: number) => `$${n.toFixed(n >= 1 ? 2 : 4)}`;
const tokens = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));

const Bar: React.FC<{ pct: number }> = ({ pct }) => (
  <div className="h-1 w-full bg-[#171A21] rounded overflow-hidden">
    <div
      className={`h-full ${pct >= 90 ? "bg-red-400" : pct >= 70 ? "bg-amber-400" : "bg-[#00EC97]"}`}
      style={{ width: `${Math.min(100, pct)}%` }}
    />
  </div>
);

/**
 * AI credit per NEAR account.
 *
 * A desk administrator allocates USD credit to accounts (every call is charged at the
 * real price of the model that served it); everyone else sees their own
 * balance. The server decides who administers: nothing here is trusted.
 */
export const AccountBudgetCard: React.FC = () => {
  const [me, setMe] = useState<(AccountBudget & { unmetered?: boolean }) | null>(null);
  const [summary, setSummary] = useState<AccountBudgetSummary | null>(null);
  const [account, setAccount] = useState("");
  const [amount, setAmount] = useState("");
  const [mode, setMode] = useState<"add" | "set">("add");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    const mine = await fetchMyBudget();
    setMe(mine);
    if (mine?.unmetered) {
      setSummary(await fetchAccountBudgets());
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const submit = async () => {
    setError(null);
    setNotice(null);
    const value = Number(amount);
    if (!account.trim()) return setError("Enter the NEAR account to fund.");
    if (!Number.isFinite(value) || value < 0) return setError("Enter a valid USD amount.");
    setBusy(true);
    const res = await setAccountBudget(
      account.trim(),
      mode === "add" ? { add_usd: value } : { allocated_usd: value }
    );
    setBusy(false);
    if (!res.ok) return setError(res.error);
    setNotice(`${res.budget.account_id} now has ${usd(res.budget.allocated_usd)} of AI credit.`);
    setAmount("");
    load();
  };

  const isAdmin = !!me?.unmetered;

  return (
    <div className="bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3 font-mono">
      <div className="flex items-center justify-between border-b border-[#1A1D24] pb-2.5">
        <div className="flex items-center gap-2">
          <Wallet className="w-3.5 h-3.5 text-[#00EC97]" />
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-[#EDEDEF]">
            AI Budget per Account
          </h2>
        </div>
        <button
          onClick={load}
          title="Refresh"
          className="text-[#7E8492] hover:text-[#EDEDEF] transition-colors"
        >
          <RefreshCw className="w-3 h-3" />
        </button>
      </div>

      {!me && <p className="text-[11px] text-[#7E8492]">Reading your AI budget...</p>}

      {me && !isAdmin && (
        <div className="flex flex-col gap-2">
          <p className="text-[11px] text-[#7E8492] leading-relaxed">
            A desk administrator assigns AI credit to your account. Each request is charged at the price of
            the model tier you pick.
          </p>
          <div className="flex items-baseline justify-between text-[11px]">
            <span className="text-[#B4BAC7]">{me.account_id}</span>
            <span className="text-[#00EC97]">{usd(me.remaining_usd)} left</span>
          </div>
          <Bar pct={me.percent_used} />
          <div className="flex justify-between text-[10px] text-[#555C6E]">
            <span>
              {usd(me.spent_usd)} of {usd(me.allocated_usd)} used
            </span>
            <span>
              {tokens(me.total_tokens)} tokens - {me.calls} calls
            </span>
          </div>
          {me.allocated_usd <= 0 && (
            <p className="text-[11px] text-amber-400">
              No credit assigned yet. Ask a desk administrator to fund this account.
            </p>
          )}
        </div>
      )}

      {me && isAdmin && summary && (
        <>
          <div className="grid grid-cols-3 gap-2 text-[10px]">
            <div className="bg-[#0B0D11] border border-[#1A1D24] rounded p-2">
              <div className="text-[#555C6E] uppercase">Desk ceiling</div>
              <div className="text-[#EDEDEF] text-xs">{usd(summary.ceiling_usd)}</div>
            </div>
            <div className="bg-[#0B0D11] border border-[#1A1D24] rounded p-2">
              <div className="text-[#555C6E] uppercase">Allocated</div>
              <div className="text-[#EDEDEF] text-xs">{usd(summary.allocated_usd)}</div>
            </div>
            <div className="bg-[#0B0D11] border border-[#1A1D24] rounded p-2">
              <div className="text-[#555C6E] uppercase">Unallocated</div>
              <div className="text-[#00EC97] text-xs">{usd(summary.unallocated_usd)}</div>
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="flex gap-1.5">
              <input
                value={account}
                onChange={(e) => setAccount(e.target.value)}
                placeholder="account.near or 64-hex implicit"
                className="flex-1 min-w-0 bg-[#0B0D11] border border-[#1E222A] focus:border-[#00EC97]/50 rounded px-2 py-1.5 text-[11px] text-[#EDEDEF] placeholder-[#505666] outline-none focus-visible:outline-2 focus-visible:outline-[#00EC97] focus-visible:outline-offset-2"
              />
              <input
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                inputMode="decimal"
                placeholder="USD"
                className="w-20 bg-[#0B0D11] border border-[#1E222A] focus:border-[#00EC97]/50 rounded px-2 py-1.5 text-[11px] text-[#EDEDEF] placeholder-[#505666] outline-none focus-visible:outline-2 focus-visible:outline-[#00EC97] focus-visible:outline-offset-2"
              />
            </div>
            <div className="flex items-center justify-between">
              <div className="flex text-[10px] border border-[#1E222A] rounded overflow-hidden">
                {(["add", "set"] as const).map((m) => (
                  <button
                    key={m}
                    onClick={() => setMode(m)}
                    className={`px-2 py-1 uppercase ${
                      mode === m ? "bg-[#16191F] text-[#00EC97]" : "text-[#7E8492] hover:text-[#EDEDEF]"
                    }`}
                  >
                    {m === "add" ? "Add credit" : "Set total"}
                  </button>
                ))}
              </div>
              <button
                onClick={submit}
                disabled={busy}
                className="flex items-center gap-1 text-[11px] text-black bg-[#00EC97] hover:bg-[#00FFA3] disabled:opacity-40 px-2.5 py-1 rounded transition-colors"
              >
                <Plus className="w-3 h-3" />
                <span>{busy ? "Saving..." : "Allocate"}</span>
              </button>
            </div>
            {error && <p className="text-[11px] text-red-400">{error}</p>}
            {notice && <p className="text-[11px] text-[#00EC97]">{notice}</p>}
          </div>

          <div className="flex flex-col gap-2.5 mt-1">
            {summary.accounts.length === 0 && (
              <p className="text-[11px] text-[#555C6E]">
                No account has credit yet. Fund one above; accounts without credit cannot use the AI.
              </p>
            )}
            {summary.accounts.map((a) => (
              <div key={a.account_id} className="flex flex-col gap-1">
                <div className="flex items-baseline justify-between text-[11px]">
                  <button
                    onClick={() => setAccount(a.account_id)}
                    className="text-[#B4BAC7] hover:text-[#00EC97] truncate max-w-[60%] text-left"
                    title="Use this account in the form"
                  >
                    {a.account_id}
                  </button>
                  <span className="text-[#EDEDEF]">
                    {usd(a.remaining_usd)} <span className="text-[#555C6E]">left</span>
                  </span>
                </div>
                <Bar pct={a.percent_used} />
                <div className="flex justify-between text-[10px] text-[#555C6E]">
                  <span>
                    {usd(a.spent_usd)} / {usd(a.allocated_usd)}
                  </span>
                  <span>
                    {tokens(a.total_tokens)} tokens - {a.calls} calls
                  </span>
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {me && isAdmin && (
        <p className="text-[10px] text-[#555C6E] leading-relaxed border-t border-[#1A1D24] pt-2">
          An administrator is never blocked by an allocation, only by the desk ceiling. Credit is USD: a Heavy
          request draws more than a Light one.
        </p>
      )}
    </div>
  );
};
