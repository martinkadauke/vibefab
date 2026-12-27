// vibe-diktat-ton.js — the sound of the microphone for vibe-tools.js, mikro(): 16 kHz, one channel, 16 bit, a chunk of it four times a second. Runs beside the page, so typing and drawing never tear holes into it
class DiktatTon extends AudioWorkletProcessor {
  constructor() { super(); this.schritt = sampleRate / 16000; this.wo = 0; this.vor = 0; this.puffer = new Int16Array(4000); this.n = 0; this.quadrat = 0; }
  process(ein) {
    const x = ein[0] && ein[0][0]; if (!x) return true; const s = this.schritt;
    // another rate than the wanted one: each value is the middle of what lies under it, so high notes do not fold down into speech
    for (; this.wo < x.length; this.wo += s) { let v; if (s === 1) v = x[this.wo]; else { const a = Math.floor(this.wo), b = Math.min(x.length, Math.max(a + 1, Math.floor(this.wo + s))); v = 0; for (let i = a; i < b; i++) v += x[i]; v /= b - a; }
      v = Math.max(-1, Math.min(1, v)); this.quadrat += v * v; this.puffer[this.n++] = v * 32767;
      if (this.n === this.puffer.length) { this.port.postMessage({ pcm: this.puffer.buffer, laut: Math.sqrt(this.quadrat / this.n) }, [this.puffer.buffer]); this.puffer = new Int16Array(4000); this.n = 0; this.quadrat = 0; } }
    this.wo -= x.length; return true;
  }
}
registerProcessor('diktat-ton', DiktatTon);
