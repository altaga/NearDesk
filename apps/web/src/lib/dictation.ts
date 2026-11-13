/**
 * Voice input with the browser's own speech recognition (Web Speech API).
 * Heads-up: Chrome and Edge send the audio to the browser vendor's speech service to transcribe it; NearDesk
 * itself never receives the audio, only the text you then choose to send.
 */

type RecognitionEvent = { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> };
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

export function dictationSupported(): boolean {
  if (typeof window === "undefined") return false;
  const w = window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown };
  return !!(w.SpeechRecognition || w.webkitSpeechRecognition);
}

export interface DictationHandlers {
  /** text so far: finished phrases and the phrase being spoken */
  onText: (finalText: string, interim: string) => void;
  onEnd: (error?: string) => void;
}

export function startDictation(handlers: DictationHandlers, lang?: string): { stop: () => void } | null {
  const w = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
  const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
  if (!Ctor) return null;
  const rec = new Ctor();
  rec.lang = lang || navigator.language || "en-US";
  rec.continuous = true;
  rec.interimResults = true;
  let finalText = "";
  let failed: string | undefined;
  rec.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const piece = e.results[i][0].transcript;
      if (e.results[i].isFinal) finalText += piece;
      else interim += piece;
    }
    handlers.onText(finalText, interim);
  };
  rec.onerror = (e) => {
    failed = e.error === "not-allowed" ? "Microphone access was denied." : e.error === "no-speech" ? undefined : `Speech recognition failed (${e.error}).`;
  };
  rec.onend = () => handlers.onEnd(failed);
  try {
    rec.start();
  } catch {
    return null;
  }
  return { stop: () => rec.stop() };
}
