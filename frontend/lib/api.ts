export type Locale = "en-IN" | "hi-IN" | "ta-IN";
export type Field = { type: "text" | "integer"; value: string | number; confirmed: boolean; origin?: string | null };
export type State = {
  session_id: string; locale: Locale | null; revision: number; status: number; fields: Record<string, Field>;
  recognition_locale?: Locale | null;
  pending_context: { phase?: string; field?: string; awaiting_confirmation?: string; previous_question?: string; detected_locale?: Locale };
  consents: { external_voice?: { choice: boolean } };
};
export type Review = { complete: boolean; revision: number; snapshot_hash: string; missing_fields: string[]; display_text: string;
  payload: { fields: Record<string, Field>; field_order?: string[]; field_mapping?: Record<string, { section: string }> } };
export type Approval = { revision: number; approval_id: string; artifacts: Record<string,string> };
export type Sample = { id: string; label: string; locale: Locale; url: string; transcript?: string };
export type VoiceConfig = { external_audio: boolean; stt_path: string; tts_path: string;
  locales: {code: Locale;label: string;stt_path?: string;tts_path?: string}[]; samples: Sample[] };
export type RuleAnswer = {
  status: "supported" | "unverified" | "unresolved" | "needs_context";
  text: string; corpus_version: string;
  citations: { id: string; source_title: string; source_url: string; section: string;
    excerpt: string; checked_on: string; effective_date: string | null }[];
};
export type Turn = {
  transcript: string; system_action: string; changed_fields: Record<string, Field>; revision: number;
  display_text: string; tts_text: string; locale: Locale | null; audio: { url: string; media_type: string } | null;
  speech_meta?: { stt_path?: string; llm_path?: string; tts_path?: string; speech_locale?: Locale };
  review?: Review; approval?: Approval; knowledge?: RuleAnswer;
};
export class ApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly speech?: Turn["speech_meta"]) { super(message); }
}
export async function call(path: string, secret?: string, options: RequestInit = {}) {
  if (!path.startsWith("/v1/")) throw new Error("Invalid application resource.");
  const headers = new Headers(options.headers);
  if (secret) headers.set("Authorization", "Bearer " + secret);
  if (typeof options.body === "string") headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...options, headers, cache: "no-store", redirect: "error" });
  if (!response.ok) {
    const info = await response.json().catch(() => null);
    const detail = typeof info?.detail === "string" ? info.detail : "Could not complete this request.";
    throw new ApiError(detail, response.status, info?.speech_meta);
  }
  return response;
}

const SESSION_KEY = "nagrik-session-v1";
let initializing: Promise<{ secret: string; state: State }> | undefined;
export async function openSession() {
  if (initializing) return initializing;
  initializing = (async () => {
    let secret: string | null = null;
    try { secret = sessionStorage.getItem(SESSION_KEY); } catch { /* Memory-only private browsing. */ }
    if (secret) {
      try {
        return {secret, state: await (await call("/v1/sessions/current", secret)).json() as State};
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 401) throw error;
      }
    }
    const created = await (await call("/v1/sessions", undefined, {method:"POST"})).json();
    try { sessionStorage.setItem(SESSION_KEY, created.secret); } catch { /* Use the current tab's memory. */ }
    return {secret: String(created.secret), state: await (await call("/v1/sessions/current", created.secret)).json() as State};
  })();
  try { return await initializing; } finally { initializing = undefined; }
}
export function forgetSession() { try { sessionStorage.removeItem(SESSION_KEY); } catch { /* No persisted credential. */ } }

export const groups = [
  { name: ["Application setup","आवेदन का क्षेत्र","விண்ணப்ப விவரம்"], keys: ["service","jurisdiction"] },
  { name: ["Applicant details","आवेदक की जानकारी","விண்ணப்பதாரர் விவரம்"], keys: ["applicant_name","purpose","address"] },
  { name: ["Income details","आय की जानकारी","வருமான விவரம்"], keys: ["income_owner","occupation","last_month_income_inr","income_period","income_frequency","annual_family_income_inr"] },
  { name: ["Document checklist","दस्तावेज़","ஆவணங்கள்"], keys: ["document_availability"] },
];
export const labels: Record<string, string[]> = {
  service:["Service","सेवा","சேவை"], jurisdiction:["Jurisdiction","क्षेत्र","பகுதி"], applicant_name:["Applicant name","आवेदक का नाम","விண்ணப்பதாரர் பெயர்"],
  purpose:["Purpose","आवेदन का कारण","நோக்கம்"], address:["Address","पता","முகவரி"], income_owner:["Income earner","कमाने वाले","வருமானம் ஈட்டுபவர்"],
  occupation:["Income source","कमाई का स्रोत","வருமான மூலம்"], last_month_income_inr:["Income for the stated period","बताई अवधि की कमाई","காலத்திற்கான வருமானம்"],
  income_period:["Income period","कमाई की अवधि","வருமானக் காலம்"], income_frequency:["Frequency","कमाई कितनी बार मिलती है","எத்தனை முறை"],
  annual_family_income_inr:["Annual family income","परिवार की सालाना आय","ஆண்டு குடும்ப வருமானம்"], document_availability:["Income proof","आय का प्रमाण","வருமானச் சான்று"],
  locale:["Language","भाषा","மொழி"],
};
export function formatValue(field: Field, locale: Locale | null) {
  if (field.type === "integer") return "₹" + Number(field.value).toLocaleString("en-IN");
  const index = locale === "hi-IN" ? 1 : locale === "ta-IN" ? 2 : 0;
  const names: Record<string, string[]> = {
    income_certificate:["Income certificate","आय प्रमाण पत्र","வருமானச் சான்றிதழ்"], "delhi.north.burari":["Burari, North Delhi","बुराड़ी, उत्तर दिल्ली","புராரி, வடக்கு டெல்லி"],
    UNKNOWN:["Availability unknown","उपलब्धता पता नहीं","இருப்பது தெரியாது"], AVAILABLE:["Available","उपलब्ध","உள்ளது"],
    UNAVAILABLE:["Unavailable","उपलब्ध नहीं","இல்லை"],
    "one month":["One month","एक महीना","ஒரு மாதம்"], "one year":["One year","एक साल","ஒரு ஆண்டு"],
    "last month":["Last month","पिछला महीना","கடந்த மாதம்"], "last year":["Last year","पिछला साल","கடந்த ஆண்டு"],
    monthly:["Monthly","हर महीने","மாதந்தோறும்"], yearly:["Yearly","हर साल","ஆண்டுதோறும்"], self:["Self","स्वयं","நானே"],
  };
  return names[String(field.value)]?.[index] ?? String(field.value);
}
