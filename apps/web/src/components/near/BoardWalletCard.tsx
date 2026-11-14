"use client";

import React, { useEffect, useState } from "react";
import { Wallet, Copy, ExternalLink, RefreshCw } from "lucide-react";
import { BoardWallet, fetchBoardWallet } from "../../lib/api";

/** The board's own mainnet wallet: the account its DID names. Fund only what you accept the board to swap. */
export const BoardWalletCard: React.FC = () => {
  const [wallet, setWallet] = useState<BoardWallet | null>(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = async () => {
    setLoading(true);
    const w = await fetchBoardWallet();
    setWallet(w);
    setFailed(!w);
    setLoading(false);
  };

  useEffect(() => {
    load();
  }, []);

  const copy = async () => {
    if (!wallet) return;
    try {
      await navigator.clipboard.writeText(wallet.account_id);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked: the address is selectable on screen */
    }
  };

  return (
    <div data-testid="board-wallet" className="bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3 text-xs">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-[#EDEDEF] font-semibold">
          <Wallet className="w-4 h-4 text-[#00EC97]" />
          Board wallet (NEAR mainnet)
        </div>
        <button onClick={load} title="Refresh" className="p-1 text-[#7E8492] hover:text-[#00EC97]">
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {failed && <div className="text-red-400">The wallet could not be read from the board right now.</div>}

      {wallet && (
        <>
          <p className="text-[#7E8492] leading-relaxed">
            This is the board&apos;s own account, the one its DID names. When you approve a swap, the board signs the deposit from here. It
            holds only what you send it.
          </p>
          <div>
            <div className="text-[10px] text-[#555C6E] uppercase tracking-wider mb-1">Address (send funds here)</div>
            <div className="flex items-center gap-2">
              <code data-testid="board-wallet-address" className="flex-1 break-all text-[#EDEDEF] bg-[#090A0D] border border-[#1A1D24] rounded px-2 py-1.5 select-all">
                {wallet.account_id}
              </code>
              <button onClick={copy} title="Copy address" className="p-1.5 text-[#7E8492] hover:text-[#00EC97] border border-[#1E222A] rounded">
                <Copy className="w-3.5 h-3.5" />
              </button>
              <a href={wallet.explorer_url} target="_blank" rel="noreferrer" title="View on NearBlocks" className="p-1.5 text-[#7E8492] hover:text-[#00EC97] border border-[#1E222A] rounded">
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
            {copied && <div className="text-[#00EC97] mt-1">Copied.</div>}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div className="bg-[#090A0D] border border-[#1A1D24] rounded p-2">
              <div className="text-[10px] text-[#555C6E] uppercase tracking-wider">NEAR balance</div>
              <div data-testid="board-wallet-balance" className="text-[#EDEDEF] text-sm">
                {wallet.near_balance} NEAR
              </div>
              {!wallet.exists && <div className="text-amber-300 mt-0.5">Not funded yet: the account does not exist on mainnet.</div>}
            </div>
            <div className="bg-[#090A0D] border border-[#1A1D24] rounded p-2">
              <div className="text-[10px] text-[#555C6E] uppercase tracking-wider">Cap per swap</div>
              <div className="text-[#EDEDEF] text-sm">${wallet.swap_max_usd}</div>
            </div>
          </div>
          <div className="bg-[#090A0D] border border-[#1A1D24] rounded p-2" data-testid="board-wallet-tokens">
            <div className="text-[10px] text-[#555C6E] uppercase tracking-wider">Tokens held</div>
            {wallet.tokens && wallet.tokens.length > 0 ? (
              wallet.tokens.map((t) => (
                <div key={t.contract} className="flex justify-between text-[#EDEDEF] text-sm">
                  <span>{t.symbol}</span>
                  <span>{t.balance}</span>
                </div>
              ))
            ) : (
              <div className="text-[#7E8492]">None. A swap starts from a NEAR token (such as wNEAR) that the board holds.</div>
            )}
          </div>
          <p className="text-[#555C6E]">
            To give the board money to work with, send NEAR or tokens to the address above. It can only spend it on swaps you approve, up to the cap per swap.
          </p>
          <p className="text-[#555C6E]">
            Swaps need your approval, can start only from a NEAR token this wallet holds, and need a little NEAR (about 0.02) for gas.
          </p>
        </>
      )}
    </div>
  );
};
