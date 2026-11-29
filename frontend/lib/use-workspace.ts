"use client";
import { useEffect, useRef, useState } from "react";
import { ApiError, Approval, call, openSession, Review, Sample, State, Turn, VoiceConfig } from "./api";
import { startCapture, type Capture } from "./recorder";
import { device, downloadBlob, type Result } from "./telemetry";

type Entry = { id: string; input: Result["input"]; result: Turn; test: Result };
type Playable = {id: string; result: Pick<Turn,"audio"|"approval"|"review"|"changed_fields">};
type Submission = { id: string; kind: Result["input"]; revision: number; text?: string; audio?: Blob;
  sample?: string; releasedAt?: number; hash?: string };
type Player = { element: HTMLAudioElement; url: string; turnId?: string; needsGesture?: boolean };
type Notice = { message: string; playback?: boolean };

export function useWorkspace() {
  const [state, setState] = useState<State | null>(null);
  const [config, setConfig] = useState<VoiceConfig | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [failedResults, setFailedResults] = useState<Result[]>([]);
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [micPending, setMicPending] = useState(false);
  const [playing, setPlaying] = useState<"reply" | "sample" | null>(null);
  const [replyId, setReplyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [retry, setRetry] = useState<Submission | null>(null);
  const [consentNeeded, setConsentNeeded] = useState(false);
  const [review, setReview] = useState<Review | null>(null);
  const [approval, setApproval] = useState<Approval | null>(null);
  const [ended, setEnded] = useState(false);
  const [loadId, reload] = useState(0);
  const sessionId = useRef("");
  const announcedApproval = useRef<string | null>(null);
  const restoredApprovedRevision = useRef<number | null>(null);
  const busyRef = useRef(false);
  const micRef = useRef<Capture | null>(null);
  const micAttempt = useRef(0);
  const pressed = useRef(false);
  const audio = useRef<Player | null>(null);
  const mediaElement = useRef<HTMLAudioElement | null>(null);
  const sequence = useRef(0);
  const active = useRef(true);
  const input = useRef<HTMLInputElement>(null);
  const candidate = state?.pending_context.phase === "CONFIRM_LANGUAGE" ? state.pending_context.detected_locale : null;
  const displayLocale = state?.locale ?? candidate ?? "en-IN";
  const index = displayLocale === "hi-IN" ? 1 : displayLocale === "ta-IN" ? 2 : 0;
  const t = (en: string, hi: string, ta: string) => [en, hi, ta][index];

  function stopSound() {
    sequence.current++;
    const p = audio.current;
    if (p) { p.element.pause(); p.element.removeAttribute("src"); URL.revokeObjectURL(p.url); audio.current = null; }
    setPlaying(null); setReplyId(null);
  }
  function cancelMic() {
    micAttempt.current++;
    pressed.current = false; micRef.current?.cancel(); micRef.current = null;
    setListening(false); setMicPending(false);
  }
  useEffect(() => {
    let live = true;
    active.current = true;
    Promise.all([openSession(), call("/v1/voice-config").then(r => r.json() as Promise<VoiceConfig>).catch(() => null)])
      .then(([opened, cfg]) => {
        if (!live) return;
        sessionId.current = opened.session_id;
        restoredApprovedRevision.current = opened.status === 4 ? opened.revision : null;
        setState(opened); setConfig(cfg); setEnded(false);
        setNotice(cfg ? null : {message:"Voice settings could not load. You can type or select an answer."});
      }).catch(e => { if (live) setNotice({message: e.message}); });
    const hide = () => { if (document.hidden) { cancelMic(); stopSound(); } };
    document.addEventListener("visibilitychange", hide);
    return () => { live = false; active.current = false; cancelMic(); stopSound(); document.removeEventListener("visibilitychange", hide); };
  }, [loadId]);

  async function refresh() {
    const fresh: State = await (await call("/v1/sessions/current")).json();
    if (fresh.session_id !== sessionId.current) throw new ApiError("This session has ended.", 401);
    if (active.current) {
      setState(fresh);
      setReview(previous => previous?.revision === fresh.revision ? previous : null);
      setApproval(previous => previous?.revision === fresh.revision && fresh.status === 4 ? previous : null);
    }
    return fresh;
  }
  function lock() {
    if (busyRef.current || !sessionId.current) return false;
    busyRef.current = true; setBusy(true); setNotice(null); return true;
  }
  function unlock() { busyRef.current = false; setBusy(false); }
  function closeSession() {
    sessionId.current = ""; announcedApproval.current = null; restoredApprovedRevision.current = null;
    setState(null); setEnded(true); setReview(null); setApproval(null); setEntries([]); setFailedResults([]);
    setConsentNeeded(false); cancelMic(); stopSound(); setRetry(null);
  }
  useEffect(() => {
    if (!state?.expires_at) return;
    const deadline = Date.parse(state.expires_at);
    const expire = () => { if (Date.now() >= deadline) { closeSession(); setNotice(null); } };
    const timer = window.setTimeout(expire, Math.max(0, deadline - Date.now()));
    document.addEventListener("visibilitychange", expire);
    return () => { clearTimeout(timer); document.removeEventListener("visibilitychange", expire); };
  }, [state?.expires_at]);
  function failed(e: unknown) {
    const err = e instanceof Error ? e : new Error("Request failed");
    setNotice({message: err.message});
    if (e instanceof ApiError && e.status === 401) {
      closeSession();
    }
  }
  function updateTest(id: string, patch: Partial<Result>) {
    setEntries(current => current.map(e => e.id === id ? {...e,test:{...e.test,...patch}} : e));
  }
  async function play(blob: Blob, kind: "reply" | "sample", seq: number, onPlaying?: () => void, onError?: () => void, turnId?: string) {
    if (seq !== sequence.current || !active.current) return;
    const url = URL.createObjectURL(blob), element = mediaElement.current ?? new Audio();
    mediaElement.current = element;
    audio.current = { element, url, turnId };
    element.onplaying = () => { if (seq === sequence.current) { setPlaying(kind); onPlaying?.(); } };
    element.onended = () => { if (seq === sequence.current) stopSound(); };
    element.onerror = () => { if (seq === sequence.current) { onError?.(); stopSound(); } };
    element.src = url;
    await element.play();
  }
  async function hear(entry: Playable, releasedAt?: number) {
    if (!entry.result.audio) return;
    const blocked = audio.current?.needsGesture && audio.current.turnId === entry.id ? audio.current : null;
    if (!blocked) stopSound();
    setNotice(null); setReplyId(entry.id);
    const seq = sequence.current;
    const problem = () => {
      setNotice({playback:true, message: entry.result.approval || entry.id === state?.pending_context.completion_turn_id
        ? t("Your PDFs are ready. Use replay to hear the draft status.", "आपकी PDF तैयार हैं। ड्राफ्ट की स्थिति सुनने के लिए फिर सुनें दबाएँ।", "உங்கள் PDF கோப்புகள் தயாராக உள்ளன. வரைவின் நிலையை மீண்டும் கேட்கலாம்.")
        : entry.result.review
        ? t("Your summary is ready. Use replay to hear it.", "आपका सारांश तैयार है। सुनने के लिए फिर सुनें दबाएँ।", "சுருக்கம் தயாராக உள்ளது. கேட்க மீண்டும் இயக்கவும்.")
        : Object.keys(entry.result.changed_fields).length
        ? t("Your answer is saved. Replay the reply to hear it again.", "आपका जवाब सेव है। दोबारा सुनने के लिए रीप्ले दबाएँ।", "உங்கள் பதில் சேமிக்கப்பட்டது. மீண்டும் கேட்கவும்.")
        : t("The reply is available below. You can replay its audio.", "जवाब नीचे है। आवाज़ दोबारा सुन सकते हैं।", "பதில் கீழே உள்ளது. மீண்டும் கேட்கலாம்.")});
      updateTest(entry.id, {playback:"failed"});
    };
    try {
      // A tap can start the already downloaded, authenticated WAV if autoplay was blocked.
      if (blocked) { await blocked.element.play(); blocked.needsGesture = false; return; }
      const response = await call(entry.result.audio.url);
      const path = response.headers.get("X-TTS-Path");
      if (path) updateTest(entry.id,{tts:path});
      const file = await response.blob();
      await play(file,"reply",seq,() => {
        const elapsed = releasedAt === undefined ? null : Math.round(performance.now() - releasedAt);
        updateTest(entry.id, {playback:"playing", ...(elapsed !== null ? {release_to_first_playing_ms:elapsed} : {})});
      },problem,entry.id);
    } catch (error) {
      if (seq !== sequence.current) return;
      if (error instanceof ApiError && error.status === 401) { failed(error); return; }
      problem();
      if (error instanceof DOMException && error.name === "NotAllowedError" && audio.current?.turnId === entry.id) {
        audio.current.needsGesture = true; setReplyId(null);
      } else stopSound();
    }
  }
  function replayCompletion() {
    const id = state?.pending_context.completion_turn_id;
    if (!id || state.status !== 4 || state.pending_context.phase !== "COMPLETED") return;
    return hear({id,result:{audio:{url:"/v1/voice-turns/" + encodeURIComponent(id) + "/audio",media_type:"audio/wav"},changed_fields:{}}});
  }
  async function submit(s: Submission) {
    if (!state || !lock()) return;
    stopSound(); setRetry(null);
    let committed = false;
    try {
      let body: BodyInit;
      if (s.audio) {
        const form = new FormData();
        form.set("audio", s.audio, "utterance.wav"); form.set("turn_id",s.id); form.set("expected_revision",String(s.revision));
        if (s.sample) form.set("sample_id",s.sample);
        if (s.hash) form.set("snapshot_hash",s.hash);
        body = form;
      } else {
        body = JSON.stringify({turn_id:s.id,expected_revision:s.revision,text:s.text,...(s.hash ? {snapshot_hash:s.hash} : {})});
      }
      const result: Turn = await (await call("/v1/voice-turns",{method:"POST",body},state.csrf_token)).json();
      if (state.session_id !== sessionId.current) return;
      committed = true;
      const test: Result = {...device(),at:new Date().toISOString(),locale:result.locale || result.speech_meta?.speech_locale || null,
        input:s.kind,stt:result.speech_meta?.stt_path ?? (s.audio ? "unreported" : "text"),
        llm:result.speech_meta?.llm_path ?? "unreported",tts:result.speech_meta?.tts_path ?? "unreported",
        outcome:result.system_action,playback:"not-played",release_to_first_playing_ms:null};
      const entry: Entry = {id:s.id,input:s.kind,result,test};
      setEntries(prev => [...prev.filter(e => e.id !== s.id),entry]);
      setState(prev => prev ? {...prev,revision:result.revision,locale:result.locale,fields:{...prev.fields,...result.changed_fields}} : prev);
      setReview(prev => result.review ?? (prev?.revision === result.revision ? prev : null));
      setApproval(prev => result.approval ?? (prev?.revision === result.revision ? prev : null));
      // Start fetching playback as soon as the transaction acknowledgement arrives.
      const completion = result.approval;
      const repeatCompletion = completion && (announcedApproval.current === completion.approval_id ||
        restoredApprovedRevision.current === completion.revision);
      if (completion) announcedApproval.current = completion.approval_id;
      if (result.audio && !repeatCompletion) void hear(entry,s.releasedAt);
      else if (result.review) {
        setNotice({playback:true, message:t("Voice playback is unavailable. You can read your summary here.",
          "अभी आवाज़ उपलब्ध नहीं है। आप अपना सारांश यहाँ पढ़ सकते हैं।", "இப்போது குரல் கிடைக்கவில்லை. உங்கள் சுருக்கத்தை இங்கே படிக்கலாம்.")});
      } else if (Object.keys(result.changed_fields).length) {
        setNotice({message:t("Answer saved. Read-back is shown in text.", "जवाब सेव है। नीचे लिखित जवाब पढ़ें।", "பதில் சேமிக்கப்பட்டது. கீழே படிக்கவும்.")});
      }
      await refresh();
      return result;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) failed(e);
      else if (committed) setNotice({message:t("Your turn was saved. Refresh the draft to see its latest state.", "आपका जवाब सेव है। ड्राफ्ट दोबारा खोलें।", "பதில் சேமிக்கப்பட்டது. வரைவை மீண்டும் திறக்கவும்.")});
      else {
        failed(e);
        const speech=e instanceof ApiError ? e.speech : undefined;
        setFailedResults(prev => [...prev,{...device(),at:new Date().toISOString(),locale:speech?.speech_locale||state?.locale||null,
          input:s.kind,stt:speech?.stt_path??(s.audio ? "unreported" : "text"),llm:speech?.llm_path??"unreported",tts:speech?.tts_path??"unreported",
          outcome:e instanceof ApiError ? "HTTP "+e.status : "network failure",playback:"not-played",release_to_first_playing_ms:null}]);
        if (!(e instanceof ApiError) || e.status === 423 || e.status >= 500) setRetry(s);
        if (e instanceof ApiError && e.status === 403 && s.kind === "microphone" && e.speech) {
          // An open tab may still have local routing after the server switches to Sarvam.
          setConsentNeeded(true); setRetry(s);
          const fresh = await call("/v1/voice-config").then(r=>r.json() as Promise<VoiceConfig>).catch(()=>null);
          if (fresh) setConfig(fresh);
        }
        if (e instanceof ApiError && e.status === 409) { setApproval(null); setReview(null); await refresh().catch(failed); }
      }
    } finally { unlock(); }
  }
  const submission = (kind: Result["input"]): Submission => ({
    id: crypto.randomUUID(),kind,revision:state!.revision,hash:review?.complete ? review.snapshot_hash : undefined,
  });
  function sendText(text: string, kind: "text" | "choice" = "text") {
    if (state && text.trim() && !listening && !micPending) return submit({...submission(kind),text:text.trim()});
  }
  async function beginMic() {
    if (!state || busyRef.current || pressed.current || micRef.current) return;
    const recognitionLocale = state.recognition_locale === undefined ? state.locale ?? candidate : state.recognition_locale;
    const path = config?.locales.find(l => l.code === recognitionLocale)?.stt_path ?? config?.stt_path;
    if (!path || path === "unavailable") {
      setNotice({message:t("New recordings cannot be transcribed here. You can type or use a labelled sample.",
        "यहाँ नई रिकॉर्डिंग को शब्दों में नहीं बदल सकते। आप लिख सकते हैं या नमूना चला सकते हैं।",
        "இங்கு புதிய பதிவை எழுத்தாக மாற்ற முடியாது. தட்டச்சு செய்யலாம் அல்லது மாதிரியைப் பயன்படுத்தலாம்.")});
      return;
    }
    if (path.startsWith("sarvam/") && !state.consents?.external_voice?.choice) { setConsentNeeded(true); return; }
    stopSound(); setNotice(null); pressed.current = true; setMicPending(true);
    const attempt = ++micAttempt.current;
    const s = submission("microphone");
    try {
      const capture = await startCapture((blob,end) => {
        pressed.current = false; micRef.current = null; setListening(false); setMicPending(false);
        if (active.current) void submit({...s,audio:blob,releasedAt:end});
      }, () => pressed.current && active.current && micAttempt.current===attempt);
      if (capture) { micRef.current = capture; setListening(true); }
    } catch (e) {
      if (micAttempt.current!==attempt) return;
      pressed.current = false;
      setNotice({message: (e instanceof DOMException && e.name === "NotAllowedError")
        ? t("Microphone access is off. Enable it in your browser, type, or try a sample.", "माइक की अनुमति बंद है। ब्राउज़र में चालू करें, टाइप करें या नमूना सुनें।", "மைக்ரோஃபோன் அனுமதி இல்லை. தட்டச்சு செய்யலாம் அல்லது மாதிரியைக் கேட்கலாம்.")
        : e instanceof Error ? e.message : "Could not start recording."});
    } finally { if (micAttempt.current===attempt) setMicPending(false); }
  }
  function endMic() {
    const releasedEarly = pressed.current && !micRef.current;
    pressed.current = false;
    micRef.current?.stop();
    if (releasedEarly) {
      setMicPending(false);
      setNotice({message:t("Hold the microphone until you see ‘Listening’, then speak.",
        "‘सुन रहा है’ दिखने तक माइक दबाए रखें, फिर बोलें।",
        "‘கேட்கிறது’ என்று தோன்றும் வரை மைக்கை அழுத்திப் பிடித்துப் பேசுங்கள்.")});
    }
  }
  async function consent(allow: boolean) {
    if (!state || !lock()) return;
    try {
      await call("/v1/sessions/current/voice-consent",{method:"POST",body:JSON.stringify({allow})},state.csrf_token);
      await refresh(); setConsentNeeded(false);
      if (!allow) { setRetry(null); input.current?.focus(); }
      else if (retry?.kind === "microphone") {
        setNotice({message:t("Permission saved. Retry to send this recording.",
          "अनुमति सेव हुई। इस रिकॉर्डिंग को भेजने के लिए फिर कोशिश करें।",
          "அனுமதி சேமிக்கப்பட்டது. இந்தப் பதிவை அனுப்ப மீண்டும் முயல்க.")});
      }
    } catch (e) { failed(e); } finally { unlock(); }
  }
  async function sample(clip: Sample, use: boolean) {
    if (!state || !lock()) return;
    stopSound(); const seq = sequence.current;
    try {
      const file = await (await call(clip.url)).blob();
      if (!use) await play(file,"sample",seq);
      else {
        unlock();
        await submit({...submission("sample"),audio:file,sample:clip.id});
      }
    } catch (e) { failed(e); } finally { unlock(); }
  }
  async function openReview() {
    if (!state || busyRef.current) return;
    if (state.status === 4) {
      if (!lock()) return;
      try {
        const current: Review = await (await call("/v1/review")).json();
        const fresh = await refresh();
        if (current.revision !== fresh.revision) return;
        setReview(current);
        return current;
      } catch (error) { failed(error); } finally { unlock(); }
      return;
    }
    if (state.locale) {
      const entry = entries.findLast(e => e.result.review && e.result.revision === state.revision);
      if (entry?.result.review && review?.snapshot_hash === entry.result.review.snapshot_hash &&
          ["REVIEW","PARTIAL_REVIEW"].includes(state.pending_context.phase ?? "")) {
        if (entry.result.audio && replyId !== entry.id) void hear(entry);
        return entry.result.review;
      }
      const turn = await sendText(t("review","सारांश","சுருக்கம்"),"choice");
      return turn?.review;
    }
    if (!lock()) return;
    stopSound();
    try {
      const r: Review = await (await call("/v1/review",{method:"POST",body:JSON.stringify({expected_revision:state.revision})},state.csrf_token)).json();
      setReview(r); await refresh();
      return r;
    } catch (e) { failed(e); await refresh().catch(() => {}); } finally { unlock(); }
  }
  function approve() {
    if (!state || !review?.complete || state.status === 4 || review.revision !== state.revision) return;
    const text = t("I approve the draft", "मंज़ूर है", "ஒப்புதல் அளிக்கிறேன்");
    if (retry?.kind === "choice" && retry.text === text && retry.hash === review.snapshot_hash) return submit(retry);
    return submit({...submission("choice"), revision:review.revision, hash:review.snapshot_hash,
      text});
  }
  async function download(kind: string) {
    if (!lock()) return;
    try {
      const path = approval?.artifacts[kind] ?? "/v1/artifacts/" + kind;
      downloadBlob(await (await call(path)).blob(),kind+".pdf");
    } catch (e) { failed(e); await refresh().catch(() => {}); } finally { unlock(); }
  }
  async function remove() {
    if (!state || !lock()) return;
    stopSound(); cancelMic();
    try {
      await call("/v1/sessions/current",{method:"DELETE",body:JSON.stringify({confirm:true})},state.csrf_token);
      closeSession();
    } catch (e) { failed(e); } finally { unlock(); }
  }
  const results = [...entries.map(entry=>entry.test),...failedResults].sort((a,b)=>a.at.localeCompare(b.at));
  return {state,config,entries,results,busy,listening,micPending,playing,replyId,notice,retry,consentNeeded,setConsentNeeded,
    review,approval,ended,restart:() => reload(v=>v+1),displayLocale,index,t,input,stopSound,sendText,submit,beginMic,endMic,cancelMic,
    hear,replayCompletion,sample,consent,openReview,approve,download,remove};
}
