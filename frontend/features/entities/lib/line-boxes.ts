/** A span's client rects merged into one box per line (a range gives a rect per text node and per chip). */
export function lineBoxes(rects: Iterable<DOMRect>): DOMRect[] {
  const lines: DOMRect[] = [];
  for (const r of rects) {
    if (r.width === 0 || r.height === 0) continue;
    const line = lines.find(
      (l) => Math.min(l.bottom, r.bottom) - Math.max(l.top, r.top) > Math.min(l.height, r.height) / 2
    );
    if (!line) {
      lines.push(DOMRect.fromRect(r));
      continue;
    }
    const left = Math.min(line.left, r.left);
    const top = Math.min(line.top, r.top);
    lines[lines.indexOf(line)] = new DOMRect(
      left,
      top,
      Math.max(line.right, r.right) - left,
      Math.max(line.bottom, r.bottom) - top
    );
  }
  return lines;
}
