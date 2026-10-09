import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { describe, expect, it } from 'vitest';

const workletSource = readFileSync(new URL('../../../public/pcm16-worklet.js', import.meta.url), 'utf8');

function runWorklet(input: Float32Array, blockSizes: number[]) {
  const messages: (ArrayBuffer | { type: string })[] = [];
  let Processor: new () => { process: (inputs: Float32Array[][], outputs: Float32Array[][]) => boolean };
  class WorkletBase {
    port = {
      postMessage: (message: ArrayBuffer | { type: string }) => messages.push(message),
    };
  }
  runInNewContext(workletSource, {
    AudioWorkletProcessor: WorkletBase,
    sampleRate: 48000,
    registerProcessor: (_name: string, processor: typeof Processor) => {
      Processor = processor;
    },
  });
  const processor = new Processor!();
  let offset = 0;
  for (const size of blockSizes) {
    const end = Math.min(input.length, offset + size);
    if (end === offset) continue;
    processor.process([[input.subarray(offset, end)]], [[new Float32Array(128)]]);
    offset = end;
  }
  if (offset < input.length) {
    processor.process([[input.subarray(offset)]], [[new Float32Array(128)]]);
  }
  return messages
    .filter(
      (message): message is ArrayBuffer =>
        typeof message === 'object' && message !== null && !('type' in message),
    )
    .flatMap((buffer) => [...new Int16Array(buffer)]);
}

function sine(frequency: number, sampleCount: number): Float32Array {
  return Float32Array.from(
    { length: sampleCount },
    (_, index) => Math.sin((2 * Math.PI * frequency * index) / 48000) * 0.7,
  );
}

function rms(samples: number[]): number {
  return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
}

describe('PCM16 AudioWorklet resampler', () => {
  it('keeps 16 kHz output in ordered 320-sample chunks across input boundaries', () => {
    const input = sine(1000, 48000);
    const wholeBlocks = runWorklet(input, [input.length]);
    const variedBlocks = runWorklet(input, [127, 256, 61, 512, 128, 997]);

    expect(wholeBlocks).toHaveLength(16000);
    expect(variedBlocks).toEqual(wholeBlocks);
    expect(wholeBlocks.every((sample) => Number.isInteger(sample))).toBe(true);
  });

  it('preserves an in-band tone and attenuates frequencies above the output Nyquist limit', () => {
    const inBand = runWorklet(sine(1000, 48000), [128]);
    const aboveNyquist = runWorklet(sine(10000, 48000), [128]);

    expect(rms(inBand)).toBeGreaterThan(5000);
    expect(rms(aboveNyquist)).toBeLessThan(rms(inBand) * 0.1);
  });
});
