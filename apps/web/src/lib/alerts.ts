/** Alerts for "the agent is waiting for you": a short beep, a desktop notification, the tab title. */

const KEY = "neardesk_alerts";

export interface AlertPrefs {
  sound: boolean;
  notify: boolean;
}

export function loadAlertPrefs(): AlertPrefs {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (raw) return { sound: true, notify: false, ...JSON.parse(raw) };
  } catch {
    /* storage blocked: defaults */
  }
  return { sound: true, notify: false };
}

export function saveAlertPrefs(prefs: AlertPrefs): void {
  try {
    window.localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch {
    /* storage blocked: the choice lasts until reload */
  }
}

/** Two quick soft tones. Browsers only allow audio after the person has interacted with the page once. */
export function beep(): void {
  try {
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new Ctx();
    const tone = (freq: number, at: number) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, ctx.currentTime + at);
      gain.gain.exponentialRampToValueAtTime(0.08, ctx.currentTime + at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + 0.18);
      osc.connect(gain).connect(ctx.destination);
      osc.start(ctx.currentTime + at);
      osc.stop(ctx.currentTime + at + 0.2);
    };
    tone(660, 0);
    tone(880, 0.16);
    setTimeout(() => ctx.close().catch(() => undefined), 700);
  } catch {
    /* no audio available */
  }
}

export async function enableNotifications(): Promise<boolean> {
  if (typeof Notification === "undefined") return false;
  if (Notification.permission === "granted") return true;
  if (Notification.permission === "denied") return false;
  return (await Notification.requestPermission()) === "granted";
}

export function desktopNotify(count: number): void {
  if (typeof Notification === "undefined" || Notification.permission !== "granted" || !document.hidden) return;
  try {
    new Notification("NearDesk needs you", { body: `${count} action${count > 1 ? "s" : ""} waiting for your approval.`, tag: "neardesk-approvals" });
  } catch {
    /* some browsers only allow notifications from a service worker */
  }
}
