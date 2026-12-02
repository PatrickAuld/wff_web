export interface WorkloadFrame {
  name: string;
  paintCalls: Record<string, number>;
  changedPixels: number;
  visiblePixels: number;
  browserUpdateMs: number;
}

// Serialized by Playwright and executed inside the isolated preview page.
export async function replayWorkload(input: { start: number; elapsed: number; ambient: boolean }): Promise<WorkloadFrame[]> {
  const canvas = document.querySelector<HTMLCanvasElement>("#watchface")!;
  const context = canvas.getContext("2d")!;
  const { width, height } = canvas;
  let previous = new Uint32Array(context.getImageData(0, 0, width, height).data.buffer);
  let counts: Record<string, number> = {};
  for (const [prefix, prototype] of [["", CanvasRenderingContext2D.prototype], ["offscreen.", OffscreenCanvasRenderingContext2D.prototype]] as const) {
    for (const key of ["fill", "stroke", "drawImage", "fillRect", "strokeRect", "fillText", "strokeText", "putImageData"] as const) {
      const original = prototype[key];
      const label = prefix + key;
      Object.defineProperty(prototype, key, { configurable: true, writable: true, value(this: CanvasRenderingContext2D, ...args: unknown[]) {
        counts[label] = (counts[label] ?? 0) + 1;
        return Reflect.apply(original, this, args);
      } });
    }
  }
  const frames: WorkloadFrame[] = [];
  for (const [name, offset, ambient] of [
    ["subsecond", 17, input.ambient], ["second", 1000, input.ambient],
    ["pre-rollover", 1983, input.ambient], ["rollover", 2000, input.ambient],
    ["settle", 2250, input.ambient], ["ambient-entry", 2250, true], ["ambient-minute", 62000, true],
  ] as const) {
    counts = {};
    const begin = performance.now();
    await (window as any).workloadFace.update({ elapsedMs: input.elapsed + offset, time: new Date(input.start + offset), ambient });
    const browserUpdateMs = performance.now() - begin;
    const current = new Uint32Array(context.getImageData(0, 0, width, height).data.buffer);
    let changedPixels = 0, visiblePixels = 0;
    for (let i = 0; i < current.length; i++) {
      if (current[i] !== previous[i]) changedPixels++;
      if (current[i] >>> 24) visiblePixels++;
    }
    frames.push({ name, paintCalls: counts, changedPixels, visiblePixels, browserUpdateMs });
    previous = current;
  }
  return frames;
}
