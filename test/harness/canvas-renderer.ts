import { chromium, type Browser, type Page } from "playwright";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { replayWorkload, type WorkloadFrame } from "./workload.js";
import type { RenderConfig } from "./types.js";


const HARNESS_HTML_PATH = resolve(
  import.meta.dirname,
  "../harness-page/index.html"
);

export class CanvasRenderer {
  private browser: Browser | null = null;
  private htmlContent: string | null = null;
  private librarySource: string | null = null;

  async init(): Promise<void> {
    this.browser = await chromium.launch({ headless: true, executablePath: process.env.WFF_CHROMIUM });
    this.htmlContent = await readFile(HARNESS_HTML_PATH, "utf-8");
    // Read the compiled library to inject as a string
    const distPath = resolve(import.meta.dirname, "../../dist/index.js");
    this.librarySource = await readFile(distPath, "utf-8");
  }

  async render(config: RenderConfig): Promise<Buffer>;
  async render(config: RenderConfig, workload: true): Promise<WorkloadFrame[]>;
  async render(config: RenderConfig, workload = false): Promise<Buffer | WorkloadFrame[]> {
    if (!this.browser || !this.htmlContent || !this.librarySource) {
      throw new Error("CanvasRenderer not initialized. Call init() first.");
    }

    // Create a fresh page for each render to avoid stale state
    const page = await this.browser.newPage();
    try {
      const url = "https://wff-preview.test/";
      await page.route(url, route => route.fulfill({ contentType: "text/html", body: this.htmlContent! }));
      await page.route(url + "renderer.js", route => route.fulfill({
        contentType: "application/javascript", body: this.librarySource!,
      }));
      await page.goto(url);
      await page.addScriptTag({ type: "module", content: 'import { renderWatchFace } from "/renderer.js"; window.renderWatchFace = renderWatchFace;' });
      await page.waitForFunction(() => typeof (window as any).renderWatchFace === "function");

      // Pass render config to the page and get back a PNG data URL
      const dataUrl = await page.evaluate(
        async ({
          xml,
          assetsEntries,
          timeIso,
          ambient,
          width, height, timeZone, preview, workload,
        }) => {
          const canvas = document.getElementById(
            "watchface"
          ) as HTMLCanvasElement;

          // Convert asset entries back to a Map of ArrayBuffers
          const assets = new Map<string, ArrayBuffer>();
          for (const [name, base64] of assetsEntries) {
            const binary = atob(base64);
            const bytes = new Uint8Array(binary.length);
            for (let i = 0; i < binary.length; i++) {
              bytes[i] = binary.charCodeAt(i);
            }
            assets.set(name, bytes.buffer);
          }

          // Use the wff-web library — pass canvas + options, library handles sizing
          const elapsed = preview?.elapsedMs ?? 0;
          if (!Number.isFinite(elapsed) || elapsed < 0) throw Error("Invalid scenario elapsedMs");
          const result = await (window as any).renderWatchFace(canvas, {
            ...preview,
            ...(workload ? { random() { return 0.5; } } : {}),
            xml,
            assets,
            elapsedMs: 0, time: new Date(Date.parse(timeIso) - elapsed),
            ambient, width, height, timeZone,
          });

          if (elapsed) await result.update({ elapsedMs: elapsed, time: new Date(timeIso) });
          if (workload) { (window as any).workloadFace = result; return ""; }
          return canvas.toDataURL("image/png");
        },
        {
          workload, xml: config.watchfaceXml,
          assetsEntries: Array.from(config.assets.entries()).map(
            ([name, buf]) => [name, buf.toString("base64")]
          ),
          timeIso: config.time.toISOString(),
          ambient: config.ambient, width: config.width, height: config.height, timeZone: config.timeZone ?? "UTC", preview: config.preview,
        }
      );

      if (workload) return await page.evaluate(replayWorkload, { start: config.time.getTime(), elapsed: config.preview?.elapsedMs ?? 0, ambient: config.ambient });

      // Convert data URL to Buffer
      const base64Data = dataUrl.replace(/^data:image\/png;base64,/, "");
      const result = Buffer.from(base64Data, "base64");

      return result;
    } finally { await page.close(); }
  }

  async close(): Promise<void> {
    if (this.browser) {
      await this.browser.close();
      this.browser = null;
      this.htmlContent = null;
      this.librarySource = null;
    }
  }
}
