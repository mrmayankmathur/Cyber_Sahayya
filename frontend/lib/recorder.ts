export type Capture = { stop: () => void; cancel: () => void };

function wav16k(pcm: Float32Array, sourceRate: number): Blob {
  const target = 16000;
  const step = sourceRate / target;
  const frames = Math.min(25 * target, Math.floor(pcm.length / step));
  const buffer = new ArrayBuffer(44 + frames * 2);
  const data = new DataView(buffer);
  function label(at: number, value: string) {
    for (let i = 0; i < value.length; i++) data.setUint8(at + i, value.charCodeAt(i));
  }
  label(0, "RIFF"); data.setUint32(4, 36 + frames * 2, true); label(8, "WAVE");
  label(12, "fmt "); data.setUint32(16, 16, true); data.setUint16(20, 1, true);
  data.setUint16(22, 1, true); data.setUint32(24, target, true); data.setUint32(28, target * 2, true);
  data.setUint16(32, 2, true); data.setUint16(34, 16, true); label(36, "data"); data.setUint32(40, frames * 2, true);
  for (let i = 0; i < frames; i++) {
    const start = Math.floor(i * step), end = Math.min(pcm.length, Math.max(start + 1, Math.floor((i + 1) * step)));
    let sum = 0;
    for (let j = start; j < end; j++) sum += pcm[j];
    const value = Math.max(-1, Math.min(1, sum / (end - start)));
    data.setInt16(44 + i * 2, Math.round(value * (value < 0 ? 32768 : 32767)), true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

export async function startCapture(onStop: (wav: Blob, stoppedAt: number) => void, active: () => boolean): Promise<Capture | null> {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) throw new Error("Microphone access needs HTTPS or localhost in this browser.");
  const ctx = new AudioContext();
  let stream: MediaStream | undefined;
  let cleaned = false;
  const clean = () => {
    if (cleaned) return;
    cleaned = true;
    stream?.getTracks().forEach(track => track.stop());
    void ctx.close().catch(() => {});
  };
  try {
    await ctx.resume();
    stream = await navigator.mediaDevices.getUserMedia({ video: false,
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    if (!active()) { clean(); return null; }
    // Some mobile/headless audio services never settle addModule. PCM capture must
    // remain available even when that optional rendering thread cannot initialize.
    let timer: number;
    const loaded = ctx.audioWorklet && await Promise.race([
      ctx.audioWorklet.addModule("/recorder.worklet.js").then(() => true, () => false),
      new Promise<false>(resolve => { timer = window.setTimeout(() => resolve(false), 500); }),
    ]).finally(() => clearTimeout(timer));
    if (!active()) { clean(); return null; }
    const source = ctx.createMediaStreamSource(stream);
    const mute = ctx.createGain();
    mute.gain.value = 0;
    mute.connect(ctx.destination);
    const rate = ctx.sampleRate;
    let stoppedAt: number | undefined;
    let timeout: number;
    let node: AudioWorkletNode | ScriptProcessorNode;
    let flush: () => void;
    const finish = (data: Float32Array) => {
      if (cleaned) return;
      const end = stoppedAt ?? performance.now();
      clearTimeout(timeout);
      node.disconnect(); source.disconnect(); mute.disconnect();
      clean();
      onStop(wav16k(data, rate), end);
    };
    if (loaded) {
      const worklet = new AudioWorkletNode(ctx, "nagrik-pcm", {channelCount: 1});
      worklet.port.onmessage = ({data}: MessageEvent<Float32Array>) => finish(data);
      node = worklet;
      flush = () => worklet.port.postMessage("finish");
    } else {
      const fallback = ctx.createScriptProcessor(2048, 1, 1);
      const samples = new Float32Array(Math.ceil(rate * 25));
      let count = 0;
      fallback.onaudioprocess = ({inputBuffer}) => {
        const channel = inputBuffer.getChannelData(0);
        const n = Math.min(channel.length, samples.length - count);
        samples.set(channel.subarray(0, n), count);
        count += n;
        if (count === samples.length) finish(samples);
      };
      node = fallback;
      flush = () => finish(samples.subarray(0, count));
    }
    source.connect(node).connect(mute);
    const stop = () => {
      if (stoppedAt !== undefined || cleaned) return;
      stoppedAt = performance.now();
      flush();
    };
    timeout = window.setTimeout(stop, 25000);
    return { stop, cancel: () => { clearTimeout(timeout); node.disconnect(); source.disconnect(); mute.disconnect(); clean(); } };
  } catch (error) {
    clean();
    throw error;
  }
}
