// Capture mono PCM locally. Nothing leaves the browser until the citizen releases the button.
class PcmRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(Math.ceil(sampleRate * 25));
    this.count = 0;
    this.finished = false;
    this.port.onmessage = () => this.finish();
  }
  finish() {
    if (this.finished) return;
    this.finished = true;
    const pcm = this.samples.slice(0, this.count);
    this.port.postMessage(pcm, [pcm.buffer]);
  }
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!this.finished && channel) {
      const count = Math.min(channel.length, this.samples.length - this.count);
      this.samples.set(channel.subarray(0, count), this.count);
      this.count += count;
      if (this.count === this.samples.length) this.finish();
    }
    return !this.finished;
  }
}
registerProcessor("nagrik-pcm", PcmRecorder);
