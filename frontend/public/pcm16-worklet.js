class Pcm16Worklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.ratio = sampleRate / this.targetRate;
    this.source = [];
    this.nextSourcePosition = 0;
    this.packet = [];
    this.pcmBlocks = 0;
    this.totalSamples = 0;
    this.totalNonzeroSamples = 0;
    this.started = false;
  }

  process(inputs, outputs) {
    const output = outputs[0]?.[0];
    if (output) output.fill(0);
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    if (!this.started) {
      this.started = true;
      this.port.postMessage({ type: 'started' });
    }
    for (const sample of channel) this.source.push(sample);

    while (this.nextSourcePosition + 1 < this.source.length) {
      const left = Math.floor(this.nextSourcePosition);
      const fraction = this.nextSourcePosition - left;
      const value = this.source[left] * (1 - fraction) + this.source[left + 1] * fraction;
      this.packet.push(Math.max(-1, Math.min(1, value)));
      this.nextSourcePosition += this.ratio;
      if (this.packet.length === 320) {
        const pcm = new Int16Array(320);
        for (let i = 0; i < 320; i++) {
          const value = this.packet[i];
          pcm[i] = value < 0 ? Math.round(value * 32768) : Math.round(value * 32767);
          if (pcm[i] !== 0) this.totalNonzeroSamples += 1;
        }
        this.port.postMessage(pcm.buffer, [pcm.buffer]);
        this.pcmBlocks += 1;
        this.totalSamples += pcm.length;
        if (this.pcmBlocks % 50 === 0) {
          this.port.postMessage({
            type: 'stats',
            pcmBlocks: this.pcmBlocks,
            totalSamples: this.totalSamples,
            totalNonzeroSamples: this.totalNonzeroSamples,
          });
        }
        this.packet = [];
      }
    }

    const consumed = Math.floor(this.nextSourcePosition);
    if (consumed > 0) {
      this.source.splice(0, consumed);
      this.nextSourcePosition -= consumed;
    }
    return true;
  }
}

registerProcessor("pcm16-worklet", Pcm16Worklet);
