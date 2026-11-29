export type Result = {
  at: string; os: string; browser: string; userAgent: string; locale: string | null;
  input: "microphone" | "sample" | "text" | "choice";
  stt: string; llm: string; tts: string; outcome: string; playback: "not-played" | "playing" | "failed";
  release_to_first_playing_ms: number | null;
};
export function device() {
  const ua = navigator.userAgent;
  const browserMatch = ua.match(/(Edg|Firefox|CriOS|FxiOS|Chrome)\/([\d.]+)/);
  const safari = ua.match(/Version\/([\d.]+).*Safari/);
  const browser = browserMatch ? browserMatch[1] + " " + browserMatch[2] : safari ? "Safari " + safari[1] : "Unknown browser";
  const mobileApple = /iPhone|iPad|iPod/.test(ua) || (/MacIntel/.test(navigator.platform) && navigator.maxTouchPoints > 1);
  const os = mobileApple ? "iOS / iPadOS" : /Android/.test(ua) ? "Android" : /Mac OS X/.test(ua) ? "macOS" :
    /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : navigator.platform || "Unknown OS";
  return { os, browser, userAgent: ua };
}
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = filename;
  document.body.append(anchor); anchor.click(); anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 15000);
}
