"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ShieldCheck,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Flame,
  ArrowLeft,
} from "lucide-react";
import {
  authenticateWithMeteor,
  isMeteorInstalled,
  getStoredWalletSession,
  clearWalletSession,
  restoreWalletSessionFromIdentity,
} from "../../lib/wallet";
import { checkSession } from "../../lib/api";
import { BootScreen } from "../../components/BootScreen";
import { DEFAULT_NETWORK } from "../../lib/rpc";

export default function LoginPage() {
  const router = useRouter();
  const [network, setNetwork] = useState<"testnet" | "mainnet">(DEFAULT_NETWORK);
  const [isMeteorDetected, setIsMeteorDetected] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isCheckingSession, setIsCheckingSession] = useState<boolean>(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [authStep, setAuthStep] = useState<string>("");

  useEffect(() => {
    let cancelled = false;
    let t1: ReturnType<typeof setTimeout> | undefined;
    let t2: ReturnType<typeof setTimeout> | undefined;

    void (async () => {
      const existing = getStoredWalletSession();
      const sessionCheck = await checkSession();
      if (cancelled) return;

      if (sessionCheck.status === "valid") {
        if (!existing?.connected) {
          restoreWalletSessionFromIdentity(sessionCheck.identity);
        }
        window.location.replace("/dashboard");
        return;
      }

      if (existing?.connected && sessionCheck.status === "unauthorized") {
        clearWalletSession();
      }

      const checkExtension = () => {
        if (!cancelled && isMeteorInstalled()) setIsMeteorDetected(true);
      };
      checkExtension();
      t1 = setTimeout(checkExtension, 500);
      t2 = setTimeout(checkExtension, 1500);
      setIsCheckingSession(false);
    })();

    return () => {
      cancelled = true;
      if (t1) clearTimeout(t1);
      if (t2) clearTimeout(t2);
    };
  }, [router]);

  // 1. Primary Action: Connect Meteor Wallet
  const handleConnectMeteor = async () => {
    setIsLoading(true);
    setErrorMsg(null);
    setAuthStep("Opening Meteor Wallet approval prompt...");
    try {
      await authenticateWithMeteor(network);
      setAuthStep("Connected! Entering dashboard...");
      await new Promise((r) => setTimeout(r, 300));
      window.location.replace("/dashboard");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Meteor authentication failed";
      setErrorMsg(msg);
    } finally {
      setIsLoading(false);
      setAuthStep("");
    }
  };

  // Boot loader while the stored session is read on refresh.
  if (isCheckingSession) {
    return (
      <BootScreen
        message="Checking operator session..."
        hint="Reading secure storage and verifying wallet credentials"
      />
    );
  }

  return (
    <div className="min-h-screen bg-[#07080A] text-[#EDEDEF] flex flex-col justify-between selection:bg-[#00EC97]/20 selection:text-[#00EC97]">
      {/* Top Bar */}
      <header className="h-14 border-b border-[#14171F] px-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="flex items-center gap-2 text-xs text-[#7E8492] hover:text-[#EDEDEF] transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>Overview</span>
          </Link>
          <div className="h-4 w-[1px] bg-[#1C202B]" />
          <div className="flex items-center gap-2">
            <img
              src="/logos/logo-symbol-color-dark.png"
              alt="NearDesk Logo"
              className="w-5 h-5 object-contain"
            />
            <span className="text-xs font-semibold text-[#EDEDEF] tracking-tight">NearDesk</span>
          </div>
        </div>

        {/* Network selector */}
        <div className="hidden items-center p-0.5 bg-[#0E1015] border border-[#1A1D24] rounded text-[11px] font-mono">
          <button
            onClick={() => setNetwork("testnet")}
            className={`px-2.5 py-0.5 rounded transition-colors ${
              network === "testnet"
                ? "bg-[#00EC97]/15 text-[#00EC97] font-semibold"
                : "text-[#6B7280] hover:text-[#EDEDEF]"
            }`}
          >
            Testnet
          </button>
          <button
            onClick={() => setNetwork("mainnet")}
            className={`px-2.5 py-0.5 rounded transition-colors ${
              network === "mainnet"
                ? "bg-[#00EC97]/15 text-[#00EC97] font-semibold"
                : "text-[#6B7280] hover:text-[#EDEDEF]"
            }`}
          >
            Mainnet
          </button>
        </div>
      </header>

      {/* Main Login Card */}
      <main className="flex-1 flex items-center justify-center p-6">
        <div className="w-full max-w-sm bg-[#0C0E13] border border-[#1B1F28] rounded-xl p-7 flex flex-col gap-6 shadow-2xl">
          {/* Header */}
          <div className="flex flex-col gap-2 text-center items-center">
            <div className="w-16 h-16 flex items-center justify-center mb-1">
              <img
                src="/logos/logo-symbol-color-dark.png"
                alt="NearDesk Logo"
                className="w-full h-full object-contain"
              />
            </div>
            <h1 className="text-lg font-semibold text-[#EDEDEF] tracking-tight">
              Sign in to the desk
            </h1>
            <p className="text-xs text-[#7E8492] max-w-xs">
              Authenticate as the operator to reach your remote boards and their agents through the cloud relay.
            </p>
          </div>

          {/* Feedback messages */}
          {errorMsg && (
            <div className="p-3 bg-rose-500/10 border border-rose-500/25 rounded-lg flex items-start gap-2.5 text-xs text-rose-300">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
          )}

          {authStep && (
            <div className="p-3 bg-[#00EC97]/10 border border-[#00EC97]/25 rounded-lg flex items-center gap-2.5 text-xs text-[#00EC97]">
              <Loader2 className="w-4 h-4 animate-spin shrink-0" />
              <span>{authStep}</span>
            </div>
          )}

          {/* Primary Action Button */}
          <div className="flex flex-col gap-2.5">
            <button
              onClick={() => {
                void handleConnectMeteor();
              }}
              disabled={isLoading}
              className="w-full min-h-11 py-3 px-4 bg-[#00EC97] hover:bg-[#00D687] text-[#08090C] font-semibold text-sm rounded-lg transition-colors flex items-center justify-center gap-2 disabled:opacity-50 cursor-pointer"
            >
              {isLoading ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Flame className="w-4 h-4" />
              )}
              <span>{isLoading ? "Connecting..." : "Connect Meteor Wallet"}</span>
            </button>

            {isMeteorDetected ? (
              <div className="flex items-center justify-center gap-1.5 text-[11px] font-mono text-[#00EC97]">
                <span className="w-1.5 h-1.5 rounded-full bg-[#00EC97] animate-pulse" />
                <span>Meteor Wallet Extension Ready</span>
              </div>
            ) : (
              <p className="text-[11px] text-[#6B7280] text-center">
                Click to open Meteor Wallet approval prompt
              </p>
            )}
          </div>
        </div>
      </main>

      {/* Footer */}
      <footer className="h-10 border-t border-[#12141A] px-6 flex items-center justify-between text-[11px] text-[#555C6E] font-mono">
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-3 h-3 text-[#00EC97]" />
          <span>NEP-413 Ed25519 Standard</span>
        </div>
        <div className="flex items-center gap-2">
          <img
            src="/logos/logo-symbol-color-dark.png"
            alt="NearDesk"
            className="w-3.5 h-3.5 object-contain opacity-70"
          />
          <span>NearDesk Physical Edge</span>
        </div>
      </footer>
    </div>
  );
}
