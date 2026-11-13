"use client";

import React from "react";
import { Loader2 } from "lucide-react";

interface BootScreenProps {
  /** Short status line rendered under the spinner. */
  message?: string;
  /** Optional sub-line with secondary detail. */
  hint?: string;
}

/**
 * Full-screen boot loader used while the app restores the operator session
 * and hydrates the desk elements. Keeps the Swiss dark aesthetic intact so
 * a refresh never flashes an empty or half-rendered console.
 */
export const BootScreen: React.FC<BootScreenProps> = ({
  message = "Restoring operator session...",
  hint,
}) => {
  return (
    <div className="fixed inset-0 z-[100] bg-[#07080A] flex flex-col items-center justify-center gap-5 select-none">
      {/* Ambient emerald glow */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[420px] h-[200px] bg-[#00EC97]/5 blur-[110px] pointer-events-none rounded-full" />

      <div className="relative flex flex-col items-center gap-5">
        {/* Logo mark with pulsing ring */}
        <div className="relative w-14 h-14 rounded-2xl bg-[#10131A] border border-[#1E232E] flex items-center justify-center p-2.5 shadow-inner">
          <img
            src="/logos/logo-symbol-color-dark.png"
            alt="NearDesk Logo"
            className="w-full h-full object-contain"
          />
          <span className="absolute -inset-1.5 rounded-[18px] border border-[#00EC97]/20 animate-pulse pointer-events-none" />
        </div>

        {/* Spinner */}
        <Loader2 className="w-4 h-4 text-[#00EC97] animate-spin" />

        {/* Status copy */}
        <div className="flex flex-col items-center gap-1.5">
          <span className="text-xs font-mono text-[#EDEDEF] tracking-tight">
            {message}
          </span>
          {hint && (
            <span className="text-[11px] font-mono text-[#555C6E]">{hint}</span>
          )}
        </div>
      </div>
    </div>
  );
};

export default BootScreen;
