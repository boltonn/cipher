"use client";

import { useCallback, useState } from "react";

interface Size {
  width: number;
  height: number;
}

/**
 * Border-box size of the element the returned ref is attached to. The first reading lands at once; later ones wait
 * for `settleMs` of quiet, so dragging the window edge doesn't refetch a page on every frame.
 */
export function useElementSize(settleMs = 200) {
  const [size, setSize] = useState<Size>();
  const ref = useCallback(
    (element: HTMLElement | null) => {
      if (!element) return;
      let timer: number | undefined;
      let isFirst = true;
      const observer = new ResizeObserver(([entry]) => {
        const box = entry.borderBoxSize[0];
        const next = { width: Math.floor(box.inlineSize), height: Math.floor(box.blockSize) };
        window.clearTimeout(timer);
        if (isFirst) {
          isFirst = false;
          setSize(next);
        } else {
          timer = window.setTimeout(() => setSize(next), settleMs);
        }
      });
      observer.observe(element);
      return () => {
        observer.disconnect();
        window.clearTimeout(timer);
      };
    },
    [settleMs]
  );
  return [ref, size] as const;
}

/** As many columns of at least `minItemWidth` as fit in `width` (a grid that scrolls, so height doesn't matter). */
export function columnsThatFit({
  width,
  minItemWidth,
  gap = 0,
}: {
  width: number;
  minItemWidth: number;
  gap?: number;
}) {
  return Math.max(1, Math.floor((width + gap) / (minItemWidth + gap)));
}

interface FitPageOptions {
  /** Narrowest an item may get. Omit for a one-column list or table. */
  minItemWidth?: number;
  /**
   * Widest an item may get. With it, the column count is the one (within the two widths) whose rows fill the height
   * best, so tall cards don't leave most of a row's height empty under the last row; without it, as many as fit.
   */
  maxItemWidth?: number;
  /** Height of one item (row), fixed or worked out from the item's width (cards with an aspect-ratio image). */
  itemHeight: number | ((itemWidth: number) => number);
  /** Gap between items, both ways. */
  gap?: number;
  /** Height inside the region that isn't items, e.g. a table's header row. */
  reserved?: number;
  /** Never fewer items than this, however small the window. */
  minItems?: number;
}

/**
 * How many items fit, in whole rows, in the region the returned ref (first of the pair) is attached to: the page size for paged results
 * that sit on one screen with no scrolling. `pageSize` is undefined until the region is measured (hold the query
 * until then so the first fetch is already the right size); `columns` drives the grid's `gridTemplateColumns`.
 */
export function useFitPage({
  minItemWidth,
  maxItemWidth,
  itemHeight,
  gap = 0,
  reserved = 0,
  minItems = 1,
}: FitPageOptions) {
  const [ref, size] = useElementSize();
  if (!size || size.height <= 0) return [ref, { pageSize: undefined, columns: 1 }] as const;

  const height = size.height - reserved;
  const columnsFor = (itemWidth: number) => Math.max(1, Math.floor((size.width + gap) / (itemWidth + gap)));
  const most = minItemWidth ? columnsFor(minItemWidth) : 1;
  const fewest =
    minItemWidth && maxItemWidth ? Math.min(most, Math.ceil((size.width + gap) / (maxItemWidth + gap))) : most;

  let best = { columns: most, rows: 1, fill: -1 };
  for (let columns = most; columns >= fewest; columns--) {
    const itemWidth = (size.width - gap * (columns - 1)) / columns;
    const rowHeight = typeof itemHeight === "function" ? itemHeight(itemWidth) : itemHeight;
    const rows = Math.max(1, Math.floor((height + gap) / (rowHeight + gap)));
    const fill = (rows * rowHeight + (rows - 1) * gap) / height;
    // ties (within 3% of the height) go to more columns: more items on the page
    if (fill > best.fill + 0.03) best = { columns, rows, fill };
  }
  return [ref, { pageSize: Math.max(minItems, best.rows * best.columns), columns: best.columns }] as const;
}

/**
 * Page number for a page size that can change (the window was resized): when it does, the page moves so the first
 * item on screen stays on screen.
 */
export function usePageNumber(pageSize: number | undefined) {
  const [page, setPage] = useState(1);
  const [sizedFor, setSizedFor] = useState(pageSize);
  if (sizedFor !== pageSize) {
    setSizedFor(pageSize);
    if (sizedFor && pageSize) setPage(Math.floor(((page - 1) * sizedFor) / pageSize) + 1);
  }
  return [page, setPage] as const;
}
