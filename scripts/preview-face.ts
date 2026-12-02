import { execFileSync } from "node:child_process";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { basename, join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { CanvasRenderer } from "../test/harness/canvas-renderer.js";
import type { Scenario } from "../test/harness/types.js";

const { values, positionals } = parseArgs({ allowPositionals: true, options: {
  budget: { type: "string" }, workload: { type: "boolean" }, validator: { type: "string" }, version: { type: "string" },
  output: { type: "string" }, size: { type: "string" }, scenario: { type: "string" },
} });
if (!positionals.length || !values.output) throw Error("Usage: preview-face --output DIR [--size PIXELS] [--scenario scenario.json] FACE_DIR ...");
if (values.validator || values.version) {
  if (!values.validator || !/^[1-5]$/.test(values.version ?? "")) throw Error("Specify --validator JAR and --version 1–5 together");
}
const size = Number(values.size ?? 480);
if (!Number.isInteger(size) || size < 1 || size > 4096) throw Error("Invalid preview size");
const scenarios: Scenario[] = values.scenario ? [JSON.parse(await readFile(values.scenario, "utf8"))] : values.workload ? [
  { name: "workload", time: "2024-01-15T09:59:58Z", ambient: false, preview: { elapsedMs: 5000 } },
] : [
  { name: "interactive", time: "2024-01-15T10:10:30Z", ambient: false, preview: { elapsedMs: 5000 } },
  { name: "rollover", time: "2024-01-15T12:59:59.800Z", ambient: false, preview: { elapsedMs: 5000 } },
  { name: "ambient", time: "2024-01-15T10:10:00Z", ambient: true, preview: { elapsedMs: 5000 } },
];
if (values.budget && !values.workload) throw Error("--budget requires --workload");
const budget = values.budget ? JSON.parse(await readFile(values.budget, "utf8")) : undefined;
const renderer = new CanvasRenderer();
await renderer.init();
try {
  for (const face of positionals) {
    const xmlPath = join(face, "watchface.xml");
    if (values.validator && values.version) {
      execFileSync("java", ["-jar", values.validator, values.version, "--stop-on-fail", xmlPath], { stdio: "inherit" });
    }
    const xml = await readFile(xmlPath, "utf8");
    const resources = new Map<string, Buffer>();
    for (const [dir, prefix] of [["assets", ""], ["fonts", "res/font/"]]) {
      const entries = await readdir(join(face, dir), { recursive: true, withFileTypes: true })
        .catch((e: NodeJS.ErrnoException) => { if (e.code === "ENOENT") return []; throw e; });
      for (const entry of entries.filter(e => e.isFile())) {
        const file = join(entry.parentPath, entry.name);
        resources.set(prefix + resolve(file).slice(resolve(face, dir).length + 1), await readFile(file));
      }
    }
    try { resources.set("res/values/strings.xml", await readFile(join(face, "strings.xml"))); }
    catch (e) { if ((e as NodeJS.ErrnoException).code !== "ENOENT") throw e; }
    const out = join(values.output, basename(resolve(face)));
    await mkdir(out, { recursive: true });
    for (const scenario of scenarios) {
      if (!/^[a-z0-9-]+$/i.test(scenario.name)) throw Error("Invalid scenario name");
      const config = { watchfaceXml: xml, assets: resources, width: size, height: size,
        time: new Date(/Z|[+-]\d\d:\d\d$/i.test(scenario.time) ? scenario.time : scenario.time + "Z"),
        ambient: scenario.ambient, timeZone: scenario.timeZone ?? "UTC", preview: scenario.preview };
      if (values.workload) {
        const frames = await renderer.render(config, true);
        await writeFile(join(out, scenario.name + ".json"), JSON.stringify({ size, scenario, frames }, null, 2));
        if (budget !== undefined) {
          if (!budget || typeof budget !== "object" || !Object.keys(budget).length) throw Error("Empty workload budget");
          for (const [name, bounds] of Object.entries(budget)) {
            const frame = frames.find(f => f.name === name);
            if (!frame || !bounds || typeof bounds !== "object" || !Object.keys(bounds).length) throw Error("Invalid frame budget: " + name);
            const paintCalls = Object.values(frame.paintCalls).reduce((sum, n) => sum + n, 0);
            const metrics: Record<string, number> = { paintCalls, changedPixels: frame.changedPixels, visiblePixels: frame.visiblePixels };
            for (const [metric, range] of Object.entries(bounds)) {
              if (!Object.hasOwn(metrics, metric) || !Array.isArray(range) || range.length !== 2 ||
                  !range.every(v => Number.isSafeInteger(v) && v >= 0) || range[0] > range[1]) throw Error("Invalid bounds for " + metric);
              if (metrics[metric] < range[0] || metrics[metric] > range[1]) throw Error(
                `${face} ${name} ${metric}=${metrics[metric]} outside [${range}] (report: ${out})`);
            }
          }
        }
        continue;
      }
      const png = await renderer.render(config);
      await writeFile(join(out, scenario.name + ".png"), png);
    }
    console.log(out);
  }
} finally { await renderer.close(); }
