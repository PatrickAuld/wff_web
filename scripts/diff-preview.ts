import { readFile, writeFile } from "node:fs/promises";
import { PNG } from "pngjs";
import { compareImages } from "../test/harness/comparator.js";

const [native, browser, output] = process.argv.slice(2);
const a = await readFile(native), b = await readFile(browser);
const { width, height } = PNG.sync.read(a);
const replay = PNG.sync.read(b);
if (replay.width !== width || replay.height !== height) throw Error("Replay dimensions differ from the capture");
const diff = compareImages(a, b, { width, height });
await writeFile(output, diff.diffImage);
console.log(JSON.stringify({ width, height, diffPixels: diff.diffPixelCount, diffPercent: diff.diffPixelPercent }));
