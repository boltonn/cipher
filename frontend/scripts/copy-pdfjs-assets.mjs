// Copies the pdf.js worker and data files (character maps, standard fonts, wasm decoders, colour
// profiles) from the installed pdfjs-dist into public/pdfjs, so the PDF viewer never fetches them
// from a CDN: the app works offline. Runs on install, dev and build; public/pdfjs is gitignored.
import { cpSync, mkdirSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const require = createRequire(import.meta.url);
const source = dirname(require.resolve("pdfjs-dist/package.json"));
const target = join(import.meta.dirname, "..", "public", "pdfjs");

rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
cpSync(join(source, "legacy", "build", "pdf.worker.min.mjs"), join(target, "pdf.worker.min.mjs"));
for (const folder of ["cmaps", "standard_fonts", "wasm", "iccs"]) {
  cpSync(join(source, folder), join(target, folder), { recursive: true });
}
