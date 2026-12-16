/**
 * Generates clean, valid 16-bit PCM mono WAV Blob URLs in the browser
 * so that Demo Mode audio players can play realistic audible feedback
 * without needing external binary audio assets.
 */
const urlCache = new Map<string, string>();

export function getDemoWavUrl(seed: string, durationSec = 2.4, baseFreq = 260): string {
  const key = `${seed}:${durationSec}:${baseFreq}`;
  const cached = urlCache.get(key);
  if (cached) return cached;

  const sampleRate = 16000;
  const numSamples = Math.floor(sampleRate * durationSec);
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeString = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeString(0, 'RIFF');
  view.setUint32(4, 36 + numSamples * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // PCM format
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, numSamples * 2, true);

  let hash = 0;
  for (let i = 0; i < seed.length; i++) {
    hash = (hash * 31 + seed.charCodeAt(i)) >>> 0;
  }
  const freqShift = (hash % 7) * 14;
  const f0 = baseFreq + freqShift;

  for (let i = 0; i < numSamples; i++) {
    const t = i / sampleRate;
    // Gentle cadence modulation simulating speech syllables
    const syllableEnv = 0.5 + 0.5 * Math.sin(2 * Math.PI * 3.2 * t);
    const fade = Math.min(1, t / 0.05) * Math.min(1, (durationSec - t) / 0.08);
    const tone =
      0.55 * Math.sin(2 * Math.PI * f0 * t) +
      0.28 * Math.sin(2 * Math.PI * f0 * 1.5 * t) +
      0.17 * Math.sin(2 * Math.PI * f0 * 2.02 * t);
    const sample = Math.max(-0.95, Math.min(0.95, tone * syllableEnv * fade * 0.35));
    view.setInt16(44 + i * 2, Math.round(sample * 32767), true);
  }

  const blob = new Blob([buffer], { type: 'audio/wav' });
  const url = URL.createObjectURL(blob);
  urlCache.set(key, url);
  return url;
}
