"use client";

import { useEffect, useState } from "react";
import { Download } from "lucide-react";

interface InstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

/** Registers the service worker and offers "Install app" when the browser says the desk can be installed. */
export function PwaRegister() {
  const [installEvent, setInstallEvent] = useState<InstallPromptEvent | null>(null);

  useEffect(() => {
    if ("serviceWorker" in navigator && window.location.protocol === "https:") {
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }
    const onPrompt = (e: Event) => {
      e.preventDefault();
      setInstallEvent(e as InstallPromptEvent);
    };
    const onInstalled = () => setInstallEvent(null);
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  if (!installEvent) return null;
  return (
    <button
      onClick={async () => {
        await installEvent.prompt();
        setInstallEvent(null);
      }}
      className="fixed bottom-3 right-3 z-50 flex items-center gap-1.5 px-3 py-1.5 text-[11px] font-mono text-black bg-[#00EC97] rounded shadow-lg hover:bg-[#00FFA3]"
      aria-label="Install NearDesk as an app"
    >
      <Download className="w-3 h-3" /> Install app
    </button>
  );
}
