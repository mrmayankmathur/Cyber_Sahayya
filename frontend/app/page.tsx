"use client";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import {
  ArrowDownToLine, ArrowRight, AudioLines, BookOpen, Check, CheckCheck, ChevronDown, ChevronRight,
  CircleHelp, ClipboardCheck, FileCheck2, FileText, Globe2, Headphones, Keyboard, Landmark,
  ListChecks, LoaderCircle, LockKeyhole, MapPin, MessageSquare, Mic, Pencil, Play, RotateCcw,
  Send, ShieldCheck, Square, Volume2, Wallet, X, UserRound, Trash2, RefreshCw,
} from "lucide-react";
import { groups, labels, formatValue, type Locale, type Review } from "../lib/api";
import { downloadBlob } from "../lib/telemetry";
import { useWorkspace } from "../lib/use-workspace";
import { RuleSources } from "./rule-sources";

const languages: Record<Locale, string> = { "hi-IN":"हिन्दी", "en-IN":"English", "ta-IN":"தமிழ்" };
const groupIcons = [Landmark,UserRound,Wallet,ClipboardCheck];
const editCommands: Record<string,string> = {service:"service",jurisdiction:"jurisdiction",applicant_name:"name",purpose:"purpose",
  address:"address",income_owner:"income owner",occupation:"income source",last_month_income_inr:"amount",
  income_period:"income period",income_frequency:"frequency",annual_family_income_inr:"annual family income",document_availability:"document availability"};

function Brand() {
  return <div className="brand"><span className="brand-symbol" aria-hidden="true"><i/><i/><i/><i/><i/></span>Cyber <b>Sahayya</b></div>;
}
function Dialog({title,children,close}:{title:string;children:ReactNode;close:()=>void}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(()=>{ const d=ref.current; d?.showModal(); return ()=>d?.close(); },[]);
  return <dialog ref={ref} onCancel={e=>{e.preventDefault();close();}} className="modal" aria-labelledby="dialog-title">
    <div className="modal-head"><h2 id="dialog-title">{title}</h2><button className="square-btn" aria-label="Close" onClick={close}><X size={19}/></button></div>
    {children}
  </dialog>;
}
function Wave({right=false}:{right?:boolean}) {
  const heights=[4,7,12,7,5,10,17,10,6,16,26,16,8,13,23,33,16,10,20,38,52,31,15,25,48,64,38,21];
  return <span className={"wave " + (right ? "right" : "")} aria-hidden="true">{heights.map((h,i)=>
    <i key={i} style={{height:h+"px",animationDelay:i*31+"ms"}}/>)}</span>;
}

function ReviewSections({review,lang,t}:{review:Review;lang:Locale|null;t:(en:string,hi:string,ta:string)=>string}) {
  const language = lang === "hi-IN" ? "hi" : lang === "ta-IN" ? "ta" : "en";
  const sections = [
    {title:t("Official sections left unfilled","फ़ॉर्म के खाली हिस्से","நிரப்பப்படாத விண்ணப்பப் பகுதிகள்"), items:review.payload.official_coverage},
    {title:t("Documents in the official guidance","सरकारी निर्देशों के अनुसार दस्तावेज़","அரசு வழிகாட்டியில் உள்ள ஆவணங்கள்"), items:review.payload.document_guidance},
  ];
  return <>{sections.map(({title,items}) => {
    if (!items?.length) return null;
    const sourceKeys = [...new Set(items.map(item => item.source))];
    return <details className="review-sections" key={title}>
      <summary>{title}</summary>
      <ul>{items.map(item => <li key={item.source + item.section + item.label.en}>{item.label[language]} <small lang="en">({item.section})</small></li>)}</ul>
      {sourceKeys.map(key => {
        const source = review.payload.sources?.[key];
        return source && <a key={key} href={source.url} rel="noreferrer" target="_blank" lang="en">{source.title}</a>;
      })}
    </details>;
  })}</>;
}
export default function Home(){
  const app = useWorkspace();
  const {state,config,t,index,input,entries,displayLocale}=app;
  const [text,setText]=useState("");
  const [sheet,setSheet]=useState<"help"|"review"|"delete"|"samples"|"proof"|null>(null);
  const [log,setLog]=useState<"transcript"|"details">("transcript");
  const [sampleId,setSampleId]=useState("");
  const [seconds,setSeconds]=useState(0);
  const [editMode,setEditMode]=useState(false);
  const heldKey=useRef(false);
  const transcriptRef=useRef<HTMLElement>(null);
  const last=entries.at(-1);
  const summary=[...entries].reverse().find(e=>e.result.system_action==="review"&&e.result.revision===app.review?.revision);
  const fields=state?.fields??{};
  const serviceChosen=fields.service?.confirmed===true;
  const routed=serviceChosen && fields.jurisdiction?.confirmed===true;
  const visibleGroups=routed ? groups : [{...groups[0],keys:serviceChosen?groups[0].keys:["service"]}];
  const visibleKeys=visibleGroups.flatMap(g=>g.keys);
  const confirmed=visibleKeys.filter(k=>fields[k]?.confirmed).length;
  const fieldTotal=visibleKeys.length;
  const disable=app.busy||app.listening||app.micPending||!state||app.ended;
  const lang=state?.locale ?? null;
  const clip=config?.samples.find(c=>c.id===sampleId) ?? config?.samples.find(c=>c.locale===lang) ?? config?.samples[0];
  const canDownload=state?.status===4 || Boolean(app.approval && app.approval.revision===state?.revision);
  const completion=canDownload && entries.findLast(e=>e.result.approval?.revision===state?.revision);
  const context=state?.pending_context;
  const statusTurnId=canDownload && context?.phase==="COMPLETED" && context.completion_turn_id;
  const restoredCompletion=!last && statusTurnId;
  const restoredSummary=!last && Boolean(lang) && (context?.phase==="AWAIT_REVIEW" || context?.phase==="REVIEW")
    && config?.locales.some(l=>l.code===lang && l.tts_path?.startsWith("sarvam/"));
  const showYesNo=Boolean(lang && context?.phase!=="REVIEW" && (context?.awaiting_confirmation || context?.phase==="AWAIT_REVIEW"));
  const reviewShown=app.review?.revision===state?.revision && (context?.phase==="REVIEW" || context?.phase==="PARTIAL_REVIEW");
  const currentReply=last?.result.revision===state?.revision && last?.result.locale===lang ? last?.result.display_text : undefined;
  const ruleReply=currentReply && last?.result.knowledge;
  const prompt=(ruleReply && currentReply) || (last?.result.approval && currentReply) || (reviewShown && !canDownload && app.review?.display_text) || (!lang && context?.previous_question) || currentReply
    || context?.previous_question || t("Which language would you like to use?", "आप किस भाषा में बात करना चाहेंगे?", "எந்த மொழியில் பேச விரும்புகிறீர்கள்?");
  useEffect(()=>{ if(!app.listening) return; const start=performance.now();setSeconds(0);
    const timer=window.setInterval(()=>setSeconds(Math.min(25,Math.floor((performance.now()-start)/1000))),120);
    return ()=>window.clearInterval(timer); },[app.listening]);
  useEffect(()=>{document.documentElement.lang=displayLocale.slice(0,2);},[displayLocale]);
  useEffect(()=>{if(app.ended){setText("");setEditMode(false);setSheet(null);}},[app.ended]);
  const listen=t("Ready to listen","सुनने के लिए तैयार","கேட்கத் தயார்");
  const status=app.listening ? t("Listening","सुन रहा है","கேட்கிறது") : app.micPending ? t("Opening microphone","माइक खुल रहा है","மைக் திறக்கிறது") :
    app.busy ? t("Processing","जवाब तैयार हो रहा है","செயலாக்கம்") :
    app.playing==="reply" ? t("Speaking","बोल रहा है","பேசுகிறது") : app.replyId ? t("Preparing audio","आवाज़ तैयार हो रही है","குரல் தயாராகிறது") :
    app.playing==="sample"?t("Playing sample","नमूना चल रहा है","மாதிரி ஒலிக்கிறது") : listen;
  async function send(e:FormEvent){
    e.preventDefault(); if(!text.trim()||disable) return;
    const submitted=text; setText("");setEditMode(false);
    await app.sendText(submitted);
  }
  function choose(code:string) {
    if (Object.hasOwn(languages,code)) void app.sendText(languages[code as Locale],"choice");
  }
  function hearCompletion() {
    if (app.replyId && (app.replyId===statusTurnId || (completion && app.replyId===completion.id))) app.stopSound();
    else if (completion && completion.result.audio) void app.hear(completion);
    else void app.replayCompletion();
  }
  async function showReview(){
    const r=await app.openReview(); if(r) setSheet("review");
  }
  function edit(key?:string){
    setSheet(null);setEditMode(true);setText("");
    if(key) void app.sendText("change my "+editCommands[key],"choice");
    setTimeout(()=>{input.current?.focus();input.current?.scrollIntoView({block:"nearest",behavior:"smooth"});},30);
  }
  function metrics(){
    const report={measurement:"Microphone release or automatic stop to first HTMLAudioElement playing event. Human audibility is not inferred.", results:app.results};
    downloadBlob(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}),"cyber-sahayya-voice-results.json");
  }
  function downloads(){
    return <div className="download-list">
      <button disabled={disable} onClick={()=>app.download("filled_application")}><FileText/><span>{t("Filled application","भरा हुआ आवेदन","பூர்த்தி செய்த விண்ணப்பம்")}</span><ArrowDownToLine/></button>
      <button disabled={disable} onClick={()=>app.download("demo_slip")}><FileCheck2/><span>{t("Demo acknowledgement","डेमो पर्ची","மாதிரி ஒப்புகைச் சீட்டு")}</span><ArrowDownToLine/></button>
    </div>;
  }
  return <>
    <header className="site-head"><div className="head-inner">
      <Brand/><div className="header-actions"><span className="private-session"><LockKeyhole size={14}/>{t("Private session","निजी सत्र","தனிப்பட்ட அமர்வு")}</span>
      <button className="help-btn" aria-label={t("Session help","सत्र सहायता","அமர்வு உதவி")} onClick={()=>setSheet("help")}><CircleHelp size={19}/></button></div>
    </div></header>
    <main className="shell">
      <div className="intro">
        {routed&&<div className="service-kicker"><Landmark size={15} strokeWidth={1.8}/>{t("Delhi Revenue","दिल्ली राजस्व","டெல்லி வருவாய்த்துறை")}</div>}
        <h1>{serviceChosen?formatValue(fields.service,lang):t("Citizen services","नागरिक सेवाएँ","குடிமக்கள் சேவைகள்")}</h1>
        <div className="location">{routed&&<><MapPin size={15}/>{formatValue(fields.jurisdiction,lang)}<span className="meta-divider"/></>}<span className="demo-tag">{t("Demo draft","डेमो ड्राफ्ट","மாதிரி வரைவு")}</span></div>
      </div>
      {app.ended ? <section className="panel ended"><ShieldCheck/><h2>{t("Session closed","सत्र बंद है","அமர்வு முடிந்தது")}</h2><button className="solid" onClick={app.restart}>{t("Start a fresh session","नया सत्र शुरू करें","புதிய அமர்வு")}</button></section> :
      <div className="work-grid"><div className="main-col">
        <section className={"voice-card "+(app.listening?"recording":"")} aria-label={t("Voice assistant","वॉइस सहायक","குரல் உதவியாளர்")}>
          <div className="voice-top"><span className="voice-title"><AudioLines size={20}/>{t("Voice assistant","वॉइस सहायक","குரல் உதவியாளர்")}</span>
            <label className="language"><Globe2 size={14}/><select value={lang||""} disabled={disable} translate="no" aria-label={t("Conversation language","बातचीत की भाषा","உரையாடல் மொழி")} onChange={e=>choose(e.target.value)}>
              <option value="" disabled>{t("Auto-detect","भाषा पहचानें","தானியங்கி")}</option>{(config?.locales ?? Object.entries(languages).map(([code,label])=>({code,label}))).filter(l=>l.code in languages).map(l=>
                <option value={l.code} key={l.code}>{languages[l.code as Locale]}</option>)}</select><ChevronDown size={13}/></label></div>
          <div className="voice-core">
            <div className="status" role="status"><span className={"status-dot "+(app.listening?"live":"")}/>{status}{app.listening?" · 0:"+String(seconds).padStart(2,"0"):""}</div>
            <h2 className={prompt.length>180?"long-prompt":""} translate="no">{prompt}</h2>
            {ruleReply && <RuleSources answer={ruleReply} t={t}/>}
            {!lang && <div className="language-choices" translate="no" role="group" aria-label={t("Choose your language","अपनी भाषा चुनें","உங்கள் மொழியைத் தேர்ந்தெடுக்கவும்")}>
              {Object.entries(languages).map(([code,label])=>
                <button key={code} lang={code} disabled={disable} onClick={()=>choose(code)}>{label}</button>)}
            </div>}
            <div className="mic-stage"><Wave/><div className="mic-halo"><button className="record-button" disabled={app.busy||!state}
              aria-label={t("Hold to speak","दबाकर बोलें","அழுத்திப் பேசுங்கள்")} aria-pressed={app.listening}
              onContextMenu={e=>e.preventDefault()}
              onPointerDown={e=>{if(e.button!==0)return;e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);void app.beginMic();}}
              onPointerUp={()=>app.endMic()} onPointerCancel={app.cancelMic}
              onKeyDown={e=>{if((e.key===" "||e.key==="Enter")&&!e.repeat){e.preventDefault();heldKey.current=true;void app.beginMic();}}}
              onKeyUp={e=>{if(e.key===" "||e.key==="Enter"){e.preventDefault();heldKey.current=false;app.endMic();}}}
              onBlur={()=>{if(heldKey.current){heldKey.current=false;app.cancelMic();}}}
              onClick={e=>{if(e.detail===0&&!heldKey.current){if(app.listening)app.endMic();else void app.beginMic();}}}>
              {app.busy||app.micPending?<LoaderCircle className="spin" size={32}/>:<Mic size={34} strokeWidth={1.8}/>}
            </button></div><Wave right/></div>
            <strong className="hold-label">{app.listening?t("Release to send","भेजने के लिए छोड़ें","அனுப்ப விடுங்கள்"):t("Hold to speak","दबाकर बोलें","அழுத்திப் பேசுங்கள்")}</strong>
            <span className="hold-hint">{t("Up to 25 seconds per turn","एक बार में अधिकतम 25 सेकंड","ஒரு முறைக்கு 25 வினாடிகள் வரை")}</span>
          </div>
          <div className="voice-foot"><button className="on-dark" disabled={(!last?.result.audio&&!restoredSummary&&!restoredCompletion)||disable}
            onClick={()=>app.replyId?app.stopSound():restoredCompletion?hearCompletion():restoredSummary?void showReview():last&&app.hear(last)}>
            {app.replyId?<Square size={15}/>:<Volume2 size={16}/>}
            {app.replyId?t("Stop playback","आवाज़ रोकें","ஒலியை நிறுத்து"):restoredCompletion?t("Replay draft status","ड्राफ्ट की स्थिति फिर सुनें","வரைவின் நிலையை மீண்டும் கேட்க"):restoredSummary?t("Listen to summary","सारांश सुनें","சுருக்கத்தைக் கேட்க"):t("Replay reply","जवाब फिर सुनें","பதிலை மீண்டும் கேட்க")}</button>
            <button className="on-dark" disabled={disable} onClick={()=>edit()}><Pencil size={14}/>{t("Make a correction","सुधार करें","திருத்தம் செய்ய")}</button>
          </div>
        </section>
        {app.notice && <div role="status" className="notice"><span>{app.notice.message}</span>
          {app.retry&&<button disabled={disable} onClick={()=>app.submit(app.retry!)}><RefreshCw size={14}/> {t("Retry","फिर कोशिश करें","மீண்டும் முயற்சி")}</button>}
          {!state&&<button onClick={app.restart}>{t("Reconnect","फिर जोड़ें","மீண்டும் இணை")}</button>}
          {app.notice.playback&&last?.result.audio&&<button onClick={()=>app.hear(last)}><Volume2 size={14}/> {t("Replay","फिर सुनें","மீண்டும் கேட்க")}</button>}</div>}
        <section className="compose-box panel"><div className="section-heading"><span className="plain-icon"><Keyboard size={19}/></span>
          <h2>{editMode?t("Correct an answer","जवाब सुधारें","பதிலை திருத்தவும்"):t("Type your answer","लिखकर जवाब दें","பதிலைத் தட்டச்சு செய்யவும்")}</h2>
          {editMode&&<button className="cancel-edit" onClick={()=>{setEditMode(false);setText("");}}>{t("Cancel","रद्द","ரத்து")}</button>}
        </div>
        <form onSubmit={send}><input ref={input} value={text} onChange={e=>setText(e.target.value)} maxLength={2500}
          disabled={!state||app.listening||app.micPending} aria-label={editMode?"Correction":"Your answer"}
          placeholder={editMode?t("e.g. My income was ₹12,000","जैसे, मेरी कमाई ₹12,000 थी","எ.கா. என் வருமானம் ₹12,000"):
            t("Write a message…","अपना जवाब लिखें…","உங்கள் பதிலை எழுதுங்கள்…")}/>
          <button className="send-btn" aria-label="Send answer" disabled={disable||!text.trim()}><Send size={18}/></button></form>
        <div className="choices">
          {showYesNo ? <><button disabled={disable} onClick={()=>app.sendText(t("Yes","हाँ","ஆம்"),"choice")}><Check size={13}/>{t("Yes","हाँ","ஆம்")}</button>
          <button disabled={disable} onClick={()=>app.sendText(t("No","नहीं","இல்லை"),"choice")}><X size={13}/>{t("No","नहीं","இல்லை")}</button></>:
          context?.field==="document_availability"?[
            ["Available",t("Available","उपलब्ध है","உள்ளது")],["Unknown",t("Unknown","पता नहीं","தெரியாது")],["Unavailable",t("Unavailable","उपलब्ध नहीं","இல்லை")],
          ].map(([value,label])=><button key={value} disabled={disable} onClick={()=>app.sendText(value,"choice")}>{label}</button>):null}
          {!showYesNo && context?.field==="income_period" && [
            t("One month","एक महीना","ஒரு மாதம்"), t("One year","एक साल","ஒரு ஆண்டு"),
          ].map(label=><button key={label} disabled={disable} onClick={()=>app.sendText(label,"choice")}>{label}</button>)}
          {lang&&<button disabled={disable} onClick={()=>app.sendText("explain","choice")}><CircleHelp size={13}/>{t("Explain","समझाएँ","விளக்கவும்")}</button>}
          {routed&&lang&&!fields.applicant_name&&<button disabled={disable} onClick={()=>app.sendText("use example profile","choice")}>{t("Use example profile","उदाहरण प्रोफ़ाइल","மாதிரி விவரம்")}</button>}
        </div></section>
        <section ref={transcriptRef} className="panel history"><div role="tablist" className="tabs">
          <button role="tab" aria-selected={log==="transcript"} onClick={()=>setLog("transcript")}><MessageSquare size={16}/>{t("Transcript","बातचीत","உரையாடல்")}</button>
          <button role="tab" aria-selected={log==="details"} onClick={()=>setLog("details")}><ListChecks size={16}/>{t("Saved details","सेव जानकारी","சேமித்த விவரம்")}</button></div>
          <div role="tabpanel">{log==="transcript" ? entries.length ? <ol className="turn-log">{[...entries].reverse().map(e=><li key={e.id}>
            <span className="speaker">{e.input==="sample"?t("Sample recording","नमूना रिकॉर्डिंग","மாதிரி பதிவு"):t("You","आप","நீங்கள்")}</span><p translate="no">{e.result.transcript}</p>
            <span className="speaker assistant-name">Cyber Sahayya</span><p translate="no" lang={e.result.speech_meta?.speech_locale ?? e.result.locale ?? undefined}>{e.result.display_text}</p>
            {e.result.knowledge && <RuleSources answer={e.result.knowledge} t={t}/>}</li>)}</ol>:
            <p className="empty-msg">{t("Your words and the assistant’s replies will appear here.","आपकी बातचीत यहाँ दिखेगी।","உங்கள் உரையாடல் இங்கே தோன்றும்.")}</p>:
            Object.keys(fields).length ? <dl className="detail-list">{Object.entries(fields).map(([k,f])=><div key={k}><dt>{labels[k]?.[index]||k}</dt>
            <dd><span>{formatValue(f,lang)}<small>{f.confirmed?t("Recorded","दर्ज है","பதிவானது"):t("Awaiting confirmation","पुष्टि बाकी","உறுதி நிலுவை")}</small></span>
            <button aria-label={"Edit "+(labels[k]?.[0]||k)} disabled={disable} onClick={()=>edit(k)}><Pencil size={14}/></button></dd></div>)}</dl>:
            <p className="empty-msg">{t("Saved answers will appear here for correction.","सेव जवाब यहाँ सुधार सकते हैं।","சேமித்த பதில்களை இங்கே திருத்தலாம்.")}</p>}</div>
        </section>
      </div><aside className="side-col">
        <section className="panel progress-panel"><div className="card-heading"><span className="tile-icon"><FileText size={21}/></span><h2>{t("Your application","आपका आवेदन","உங்கள் விண்ணப்பம்")}</h2></div>
          <div className="progress-label"><span>{t("Details recorded","दर्ज जानकारी","பதிவான விவரங்கள்")}</span><b>{confirmed}<em> / {fieldTotal}</em></b></div>
          <progress value={confirmed} max={fieldTotal} aria-label={t("Details recorded","दर्ज जानकारी","பதிவான விவரங்கள்")}/>
          <ul className="groups">{visibleGroups.map((g,i)=>{const Icon=groupIcons[i];const count=g.keys.filter(k=>fields[k]?.confirmed).length;
            const current=g.keys.includes(context?.field||"") || (!state?.locale&&i===0);
            return <li key={g.name[0]} className={count===g.keys.length?"done":current?"current":""}>
              <span className="group-icon">{count===g.keys.length?<Check size={16}/>:<Icon size={16}/>}</span>
              <span>{g.name[index]}</span><small>{count===g.keys.length?<CheckCheck size={15}/>:count+" / "+g.keys.length}</small></li>;})}</ul>
          <button className="review-btn" disabled={disable} onClick={showReview}><BookOpen size={17}/>{t("Review draft","ड्राफ्ट देखें","வரைவைப் பார்க்க")}<ArrowRight size={17}/></button>
          {canDownload&&downloads()}
        </section>
        <section className="sample-panel"><div className="card-heading"><span className="tile-icon ochre"><Headphones size={21}/></span><h2>{t("Sample recordings","नमूना रिकॉर्डिंग","மாதிரி பதிவுகள்")}</h2></div>
          <p>{t("Try a pre-recorded voice sample, or type an answer of your own.","पहले से रिकॉर्ड किया नमूना चलाएँ या अपना जवाब लिखें।","முன்பதிவு செய்த குரல் மாதிரியைக் கேட்கலாம் அல்லது உங்கள் பதிலை எழுதலாம்.")}</p>
          <button className="sample-link" disabled={!config?.samples.length||disable} onClick={()=>setSheet("samples")}><Play size={13} fill="currentColor"/>{t("Try sample audio","नमूना चलाएँ","மாதிரி ஒலியை முயல்க")}<ChevronRight size={15}/></button>
        </section>
      </aside></div>}
      <footer><ShieldCheck size={15}/>{t("Private demo · Nothing is submitted to the government.","निजी डेमो · सरकारी पोर्टल पर आवेदन जमा नहीं हुआ।","தனிப்பட்ட மாதிரி · அரசு தளத்தில் சமர்ப்பிக்கப்படவில்லை.")}</footer>
    </main>
    {app.consentNeeded&&<Dialog title={t("Allow voice processing?","आवाज़ भेजने की अनुमति दें?","குரலை அனுப்ப அனுமதிக்கிறீர்களா?")} close={()=>app.setConsentNeeded(false)}>
      <p>{t("Sarvam will receive your recording and turn it into text for this application. You can type instead. You can change this choice in Session help.","आपकी रिकॉर्डिंग Sarvam को भेजी जाएगी, ताकि इस आवेदन के लिए उसे शब्दों में बदला जा सके। आप लिखकर भी जवाब दे सकते हैं। सत्र सहायता में यह अनुमति बदल सकते हैं।","இந்த விண்ணப்பத்திற்காக, உங்கள் பதிவை எழுத்தாக மாற்ற Sarvam-க்கு அனுப்புவோம். நீங்கள் தட்டச்சு செய்யலாம். அமர்வு உதவியில் இந்த அனுமதியை மாற்றலாம்.")}</p>
      <div className="modal-actions"><button className="secondary" disabled={app.busy} onClick={()=>app.consent(false)}>{t("Use text","लिखकर जवाब दें","தட்டச்சு செய்")}</button>
      <button className="solid" disabled={app.busy} onClick={()=>app.consent(true)}>{t("Allow for this session","इस सत्र के लिए अनुमति दें","இந்த அமர்விற்கு அனுமதி")}</button></div>
    </Dialog>}
    {sheet==="samples"&&<Dialog title={t("Sample recordings","नमूना रिकॉर्डिंग","மாதிரி பதிவுகள்")} close={()=>{app.stopSound();setSheet(null);}}>
      <p>{t("These recordings are synthetic. Preview a clip, then choose whether to use its words in your draft.","ये कृत्रिम आवाज़ के नमूने हैं। पहले सुनें, फिर चाहें तो उसके शब्द ड्राफ्ट में डालें।","இவை செயற்கைக் குரல் பதிவுகள். முதலில் கேட்டு, அதன் வார்த்தைகளை வரைவில் பயன்படுத்தலாம்.")}</p>
      <label className="field-label">{t("Choose a sample","नमूना चुनें","ஒரு மாதிரியைத் தேர்ந்தெடுக்கவும்")}<select value={clip?.id||""} onChange={e=>{app.stopSound();setSampleId(e.target.value);}}>
        {config?.samples.map(c=><option key={c.id} value={c.id}>{c.label}</option>)}</select></label>
      {clip?.transcript&&<blockquote>{clip.transcript}</blockquote>}
      <div className="modal-actions"><button disabled={!clip||app.busy} className="secondary" onClick={()=>app.playing==="sample"?app.stopSound():clip&&app.sample(clip,false)}>
        <Volume2 size={15}/>{app.playing==="sample"?t("Stop","रोकें","நிறுத்து"):t("Preview sample","नमूना सुनें","மாதிரி கேட்க")}</button>
        <button disabled={!clip||app.busy} className="solid" onClick={()=>{if(clip){setSheet(null);void app.sample(clip,true);}}}>{t("Use sample answer","नमूने का जवाब लें","மாதிரி பதிலை பயன்படுத்து")}</button></div>
    </Dialog>}
    {sheet==="review"&&app.review&&<Dialog title={t("Review your draft","अपना ड्राफ्ट देखें","வரைவை சரிபார்க்கவும்")} close={()=>setSheet(null)}>
      <p>{app.review.complete?t("Check each value before approving the demo PDFs.","डेमो PDF की मंज़ूरी देने से पहले हर जानकारी जाँचें।","மாதிரி PDF-க்கு ஒப்புதல் அளிக்குமுன் ஒவ்வொரு விவரத்தையும் சரிபார்க்கவும்."):
        t("You can review your progress now and add the remaining details later.","अभी तक की जानकारी देखें। बाकी जानकारी बाद में जोड़ सकते हैं।","இதுவரை உள்ள விவரங்களைப் பாருங்கள். மீதமுள்ள விவரங்களைப் பிறகு சேர்க்கலாம்.")}</p>
      <dl className="detail-list">{(app.review.payload.field_order||groups.flatMap(g=>g.keys)).map(k=>{const f=app.review!.payload.fields[k];
        return <div key={k}><dt>{labels[k]?.[index]||k}</dt><dd><span>{f?formatValue(f,lang):"—"}<small>{!f?t("Still needed","अभी बताना है","இன்னும் தேவை"):f.confirmed?t("Recorded","दर्ज है","பதிவானது"):t("Awaiting confirmation","पुष्टि बाकी","உறுதி நிலுவை")}{f?.origin==="example_profile"?" · "+t("Example profile","उदाहरण प्रोफ़ाइल","மாதிரி விவரம்"):""}</small></span>
          {f&&<button aria-label={"Edit "+k} disabled={disable} onClick={()=>edit(k)}><Pencil size={14}/></button>}</dd></div>})}</dl>
      <ReviewSections review={app.review} lang={lang} t={t}/>
      {canDownload?<><p role="status">{completion ? completion.result.display_text : state?.pending_context.previous_question}</p>{downloads()}</>:app.review.complete?<button className="solid wide" disabled={disable} onClick={app.approve}><CheckCheck size={17}/>{t("Approve and create PDFs","मंज़ूरी दें और PDF बनाएँ","ஒப்புதல் அளித்து PDF உருவாக்கு")}</button>:
        <button className="solid wide" disabled={disable} onClick={()=>{setSheet(null);if(lang)void app.sendText("continue","choice");}}>{t("Continue application","आवेदन जारी रखें","விண்ணப்பத்தைத் தொடர்")}<ArrowRight size={16}/></button>}
      {app.notice&&<p role="status">{app.notice.message}</p>}
      {(statusTurnId || (completion && completion.result.audio)) && <button className="settings-action" disabled={disable}
        onClick={hearCompletion}><Volume2 size={16}/>
        {app.replyId===(completion ? completion.id : statusTurnId)?t("Stop playback","आवाज़ रोकें","ஒலியை நிறுத்து"):t("Replay draft status","ड्राफ्ट की स्थिति फिर सुनें","வரைவின் நிலையை மீண்டும் கேட்க")}</button>}
      {summary && app.replyId === summary.id && !app.playing && <p role="status">{t("Preparing summary audio…","सारांश की आवाज़ तैयार हो रही है…","சுருக்கத்தின் குரல் தயாராகிறது…")}</p>}
      {summary?.result.audio&&<button className="settings-action" disabled={disable} onClick={()=>app.replyId===summary.id?app.stopSound():void app.hear(summary)}><Volume2 size={16}/>
        {app.replyId===summary.id?t("Stop playback","आवाज़ रोकें","ஒலியை நிறுத்து"):t("Listen to summary","सारांश सुनें","சுருக்கத்தைக் கேட்க")}</button>}
    </Dialog>}
    {sheet==="help"&&<Dialog title={t("Session help","सत्र सहायता","அமர்வு உதவி")} close={()=>setSheet(null)}>
      {state && <p>{t("Your private draft expires on", "आपका निजी ड्राफ्ट इस समय तक रहेगा", "உங்கள் தனிப்பட்ட வரைவின் காலாவதி நேரம்")}{" "}
        <time dateTime={state.expires_at}>{new Intl.DateTimeFormat(displayLocale,{dateStyle:"medium",timeStyle:"short"}).format(new Date(state.expires_at))}</time>.</p>}
      <p>{t("Hold the microphone while speaking, then release to send. You can type, replay the reply, or correct an earlier answer at any time.","बोलते समय माइक दबाए रखें और भेजने के लिए छोड़ें। आप लिखकर जवाब दे सकते हैं, दोबारा सुन सकते हैं या पहले का जवाब सुधार सकते हैं।","பேசும்போது மைக்கை அழுத்திப் பிடித்து, அனுப்ப விடுங்கள். தட்டச்சு செய்யலாம், பதிலை மீண்டும் கேட்கலாம் அல்லது திருத்தலாம்.")}</p>
      {config?.external_audio&&<div className="settings-line"><span>{t("External voice processing","बाहरी आवाज़ सेवा","வெளி குரல் சேவை")}</span>
        <button className="secondary" disabled={disable} onClick={()=>{setSheet(null);if(state?.consents.external_voice?.choice) void app.consent(false);else app.setConsentNeeded(true);}}>
        {state?.consents.external_voice?.choice?t("Turn off","बंद करें","நிறுத்து"):t("Allow…","अनुमति दें…","அனுமதி…")}</button></div>}
      <button className="settings-action" onClick={()=>setSheet("proof")}><AudioLines size={16}/>{t("Voice test results","आवाज़ जाँच के परिणाम","குரல் சோதனை முடிவுகள்")}<ChevronRight size={15}/></button>
      {state&&<button className="settings-action danger" disabled={disable} onClick={()=>setSheet("delete")}><Trash2 size={16}/>{t("Delete this session","यह सत्र हटाएँ","இந்த அமர்வை நீக்கு")}</button>}
    </Dialog>}
    {sheet==="proof"&&<Dialog title={t("Voice test results","आवाज़ जाँच के परिणाम","குரல் சோதனை முடிவுகள்")} close={()=>setSheet(null)}>
      <p>Recording release to first browser playback. The report includes the device, browser and speech paths for this tab’s turns.</p>
      {last&&<dl className="detail-list"><div><dt>Last turn</dt><dd>{last.test.os} · {last.test.browser}</dd></div><div><dt>Speech path</dt><dd>{last.test.stt} → {last.test.llm} → {last.test.tts}</dd></div>
        <div><dt>Release to playback</dt><dd>{last.test.release_to_first_playing_ms!==null?last.test.release_to_first_playing_ms+" ms":"Not measured"}</dd></div></dl>}
      <button className="solid" disabled={!app.results.length} onClick={metrics}><ArrowDownToLine size={15}/> Download results ({app.results.length})</button>
    </Dialog>}
    {sheet==="delete"&&<Dialog title={t("Delete this session?","यह सत्र हटाएँ?","இந்த அமர்வை நீக்கவா?")} close={()=>setSheet(null)}>
      <p>{t("Your draft, conversation and PDFs will be permanently deleted.","आपका ड्राफ्ट, बातचीत और PDF हमेशा के लिए हट जाएँगे।","உங்கள் வரைவு, உரையாடல் மற்றும் PDF-கள் நிரந்தரமாக நீக்கப்படும்.")}</p>
      <div className="modal-actions"><button className="secondary" onClick={()=>setSheet(null)}>{t("Keep session","सत्र रखें","அமர்வை வைத்திரு")}</button>
      <button className="solid destructive" disabled={disable} onClick={app.remove}>{t("Delete session","सत्र हटाएँ","அமர்வை நீக்கு")}</button></div>
    </Dialog>}
  </>;
}
