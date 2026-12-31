/**
 * Draws the texts of a video with Remotion. Only remotion_engine.py starts it.
 *
 *   node render.mjs install           gets the browser that draws the pictures
 *   node render.mjs check job.json    measures the texts of every picture, and makes none
 *   node render.mjs render job.json   makes transparent pictures: all, or only `frames`
 *
 * A job has: design (a file, or null for the app's own), look (its settings), texts, out, percent, frames, answer.
 */

import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { bundle } from "@remotion/bundler";
import { ensureBrowser, renderFrames, selectComposition } from "@remotion/renderer";
import { refusals } from "./guard.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const MARK = "TEXTS-MISTAKE ";
const MOST_MISTAKES = 12;
const BRIEF = 6; // pictures; a face may pass behind a text for a moment
const PATIENCE = 30_000; // milliseconds for one picture
// The page may load its own files, and nothing else. Without 'unsafe-eval', no text becomes code.
const POLICY = [
  "default-src 'none'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "font-src 'self' data:",
  "img-src 'self' data: blob:",
  "connect-src 'self'",
  "form-action 'none'",
  "base-uri 'none'",
].join("; ");

class Refused extends Error {}

const build = async (design, folder) => {
  const file = path.resolve(design ?? path.join(HERE, "src", "Standard.tsx"));
  const no = refusals(readFileSync(file, "utf8"));
  if (no.length) {
    throw new Refused(no.slice(0, MOST_MISTAKES).join("\n"));
  }
  await bundle({
    entryPoint: path.join(HERE, "src", "index.ts"),
    rootDir: HERE,
    outDir: folder,
    enableCaching: false, // a saved bundle could hold the design of another video
    webpackOverride: (config) => ({
      ...config,
      resolve: {
        ...config.resolve,
        modules: [path.join(HERE, "node_modules")],
        alias: {
          ...config.resolve?.alias,
          "texts-kit$": path.join(HERE, "src", "kit", "index.ts"),
          "texts-design$": file,
        },
      },
    }),
  });
  const page = path.join(folder, "index.html");
  const html = readFileSync(page, "utf8");
  const safe = html.replace(
    /<head>/i,
    `<head><meta http-equiv="Content-Security-Policy" content="${POLICY}">`,
  );
  if (safe === html) {
    throw new Error("The page has no place for its security policy");
  }
  writeFileSync(page, safe);
};

const run = async (command, job) => {
  const out = path.resolve(job.out);
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });
  const bundled = path.join(out, "bundle");
  const mistakes = new Map();
  const errors = [];
  const listen = ({ text, type }) => {
    if (text.startsWith(MARK)) {
      const { frame, kind, text: said } = JSON.parse(text.slice(MARK.length));
      const known = mistakes.get(kind);
      const count = (known?.count ?? 0) + 1;
      const first = !known || frame < known.frame ? { frame, said } : known;
      mistakes.set(kind, { frame: first.frame, said: first.said, count });
    } else if (type === "error") {
      errors.push(text);
    }
  };
  try {
    await build(job.design, bundled);
    const shared = {
      serveUrl: bundled,
      inputProps: { texts: job.texts, look: job.look ?? {} },
      onBrowserLog: listen,
      timeoutInMilliseconds: PATIENCE,
      logLevel: "error",
      onBrowserDownload: () => {
        throw new Error("The browser of Remotion is missing");
      },
    };
    const composition = await selectComposition({ ...shared, id: "texts" });
    const wanted = job.frames ?? Array.from({ length: composition.durationInFrames }, (_, i) => i);
    await renderFrames({
      ...shared,
      composition,
      outputDir: out,
      imageFormat: command === "check" ? "none" : "png",
      imageSequencePattern: "raw_[frame].[ext]",
      scale: (job.percent ?? 100) / 100,
      muted: true,
      concurrency: null,
      onStart: () => undefined,
      onFrameUpdate: () => undefined,
      ...(job.frames ? { frames: job.frames } : {}),
    });
    if (command === "render") {
      const digits = String(Math.max(...wanted)).length;
      const names = [digits, String(composition.durationInFrames - 1).length];
      for (const frame of wanted) {
        const raw = names
          .map((length) => path.join(out, `raw_${String(frame).padStart(length, "0")}.png`))
          .find(existsSync);
        if (!raw) {
          throw new Error(`Picture ${frame + 1} is missing`);
        }
        renameSync(raw, path.join(out, `text_${String(frame + 1).padStart(4, "0")}.png`));
      }
    }
  } finally {
    rmSync(bundled, { recursive: true, force: true });
  }
  const seen = [...mistakes].filter(([kind, { count }]) => !kind.endsWith(" face") || count >= BRIEF);
  const said = seen.map(([, one]) => one).sort((one, two) => one.frame - two.frame);
  return {
    mistakes: said
      .slice(0, MOST_MISTAKES)
      .map((one) => `At ${(one.frame / job.texts.fps).toFixed(1)} s: ${one.said}`),
    errors: errors.slice(0, 5),
  };
};

const [command, file] = process.argv.slice(2);
try {
  if (command === "install") {
    await ensureBrowser({ logLevel: "info" });
  } else if ((command === "check" || command === "render") && file) {
    const job = JSON.parse(readFileSync(file, "utf8"));
    writeFileSync(job.answer, JSON.stringify(await run(command, job)));
  } else {
    throw new Error("Unknown command");
  }
  process.exit(0);
} catch (error) {
  const kind = error instanceof Refused ? "TEXTS REFUSED" : "TEXTS STOPPED";
  console.error(`${kind}: ${error.message}`);
  process.exit(1);
}
