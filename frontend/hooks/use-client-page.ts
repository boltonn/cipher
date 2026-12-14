"use client";

import { useState } from "react";

/** Rows a dossier section shows at once: a preview, paged with the compact pager. */
export const PREVIEW_PAGE_SIZE = 5;

/** One page of a list that is already loaded whole; the page is clamped when the list shrinks. */
export function useClientPage<T>(items: T[], pageSize: number = PREVIEW_PAGE_SIZE) {
  const [requestedPage, setPage] = useState(1);
  const page = Math.min(requestedPage, Math.max(1, Math.ceil(items.length / pageSize)));
  return {
    page,
    setPage,
    pageSize,
    total: items.length,
    pageItems: items.slice((page - 1) * pageSize, page * pageSize),
  };
}
