class Pcm16Worklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.ratio = sampleRate / this.targetRate;
    this.tapCount = 31;
    this.filterHistory = new Float32Array(this.tapCount);
    this.filteredRing = new Float32Array(64);
    this.historyPosition = 0;
    this.sourceIndex = 0;
    this.nextSourcePosition = 0;
    this.coefficients = this.makeLowPass(this.ratio);
    this.packet = new Int16Array(320);
    this.packetLength = 0;
    this.pcmBlocks = 0;
    this.totalSamples = 0;
    this.totalNonzeroSamples = 0;
    this.started = false;
  }

  makeLowPass(ratio) {
    const coefficients = new Float32Array(this.tapCount);
    if (ratio <= 1.05) {
      coefficients[0] = 1;
      return coefficients;
    }
    const cutoff = 0.45 / ratio;
    const middle = (this.tapCount - 1) / 2;
    let sum = 0;
    for (let tap = 0; tap < this.tapCount; tap += 1) {
      const offset = tap - middle;
      const sinc = offset === 0
        ? 2 * cutoff
        : Math.sin(2 * Math.PI * cutoff * offset) / (Math.PI * offset);
      const window = 0.42
        - 0.5 * Math.cos((2 * Math.PI * tap) / (this.tapCount - 1))
        + 0.08 * Math.cos((4 * Math.PI * tap) / (this.tapCount - 1));
      coefficients[tap] = sinc * window;
      sum += coefficients[tap];
    }
    for (let tap = 0; tap < this.tapCount; tap += 1) {
      coefficients[tap] /= sum;
    }
    return coefficients;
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

    for (let inputIndex = 0; inputIndex < channel.length; inputIndex += 1) {
      const sample = channel[inputIndex];
      this.filterHistory[this.historyPosition] = sample;
      let filtered = 0;
      for (let tap = 0; tap < this.tapCount; tap += 1) {
        const historyIndex =
          (this.historyPosition - tap + this.tapCount) % this.tapCount;
        filtered += this.filterHistory[historyIndex] * this.coefficients[tap];
      }
      this.historyPosition = (this.historyPosition + 1) % this.tapCount;
      this.filteredRing[this.sourceIndex % this.filteredRing.length] = filtered;

      while (this.nextSourcePosition + 1 <= this.sourceIndex) {
        const left = Math.floor(this.nextSourcePosition);
        const fraction = this.nextSourcePosition - left;
        const a = this.filteredRing[left % this.filteredRing.length];
        const b = this.filteredRing[(left + 1) % this.filteredRing.length];
        this.writeSample(a * (1 - fraction) + b * fraction);
        this.nextSourcePosition += this.ratio;
      }
      this.sourceIndex += 1;
    }
    return true;
  }

  writeSample(value) {
    const clipped = Math.max(-1, Math.min(1, value));
    const pcm = clipped < 0 ? Math.round(clipped * 32768) : Math.round(clipped * 32767);
    this.packet[this.packetLength] = pcm;
    if (pcm !== 0) this.totalNonzeroSamples += 1;
    this.packetLength += 1;

    if (this.packetLength === this.packet.length) {
      this.port.postMessage(this.packet.buffer, [this.packet.buffer]);
      this.pcmBlocks += 1;
      this.totalSamples += this.packet.length;
      this.packet = new Int16Array(320);
      this.packetLength = 0;
      if (this.pcmBlocks % 50 === 0) {
        this.port.postMessage({
          type: 'stats',
          pcmBlocks: this.pcmBlocks,
          totalSamples: this.totalSamples,
          totalNonzeroSamples: this.totalNonzeroSamples,
        });
      }
    }
  }
}

registerProcessor('pcm16-worklet', Pcm16Worklet);
