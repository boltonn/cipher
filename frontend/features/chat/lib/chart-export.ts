/** Report-ready copies of an on-screen SVG chart: light-theme colours written in, rasterised at 3x for PNG. */

const SCALE = 3;

/** A token's light-theme value from the app's `:root` rules (the last one wins, as in the cascade). */
function lightToken(name: string): string {
  let value = "";
  const walk = (rules: CSSRuleList) => {
    for (const rule of Array.from(rules)) {
      if (rule instanceof CSSStyleRule && rule.selectorText === ":root") {
        value = rule.style.getPropertyValue(`--${name}`).trim() || value;
      }
      if ("cssRules" in rule && rule.cssRules) walk(rule.cssRules as CSSRuleList);
    }
  };
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      walk(sheet.cssRules);
    } catch {
      // another origin's stylesheet: not ours to read
    }
  }
  return value;
}

/**
 * The SVG as a standalone file in the light theme whatever the screen shows (reports are white pages):
 * every `var(--token)` replaced by its light value.
 */
export function standaloneSvg(svg: SVGSVGElement): string {
  const current = getComputedStyle(svg);
  const font = getComputedStyle(document.body).fontFamily;
  const markup = new XMLSerializer().serializeToString(svg);
  return markup
    .replace(
      /var\(--([\w-]+)\)/g,
      (_, name: string) => lightToken(name) || current.getPropertyValue(`--${name}`).trim() || "currentColor"
    )
    .replace("<svg", `<svg font-family="${font.replace(/"/g, "'")}, ui-sans-serif, system-ui, sans-serif"`);
}

/** The chart as a PNG blob at report resolution. */
export async function chartPng(svg: SVGSVGElement): Promise<Blob> {
  const { width, height } = svg.viewBox.baseVal;
  const image = new Image();
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(standaloneSvg(svg))}`;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = width * SCALE;
  canvas.height = height * SCALE;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Canvas is not available");
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("Could not draw the chart"))), "image/png")
  );
}

export function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = Object.assign(document.createElement("a"), { href: url, download: filename });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const fileSlug = (title: string) =>
  title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 60) || "chart";
