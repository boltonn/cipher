# App frame and fitted pages: integration notes

**Built** 2026-12-18. Frontend only.

## What it adds
The app sits on an inset panel (the sidebar's color around a rounded content panel) with no divider lines, and
the sidebar's expandable items (Search, Documentation, Admin) share one implementation. Paged lists load exactly
as many rows or cards as fit on screen, with the pager pinned in a bottom bar level with the sidebar footer, so a
paged page never scrolls. Infinite-scroll modes are unchanged.

## Requires in the target
shadcn `Sidebar` (with the `inset` variant and `SidebarInset`), Radix `Collapsible`, `tw-animate-css` (for
`animate-collapsible-down/up`), React 19 (ref callbacks that return a cleanup), the shared `Pagination` and
`PageHeader` components, and an `(app)` layout whose page wrapper is `[data-page-scroll]`.

## Data model
None.

## Files
Frontend, new (copy whole):
- `hooks/use-fit-page.ts`: `useElementSize`, `useFitPage({ minItemWidth?, itemHeight, gap, reserved })`, which
  returns `[ref, { pageSize, columns }]`, and `usePageNumber(pageSize)`, which keeps the first item on screen
  when the page size changes.
- `components/page-footer-bar.tsx`: `PageFooterBar` (h-16 bottom bar), `PagedFooter` (range · pager · extra),
  `PageFooterSlot` / `useFooterSlot` / `FooterSlotPortal` (for lists inside tabs to put their pager in the page's
  bar), and `FloatAboveFooter` (bulk-action bars float above the bar instead of taking layout space).

Frontend, changed:
- `components/app-sidebar.tsx`: one `MenuItem` (Collapsible; label = Next `Link`, chevron = `SidebarMenuAction`
  toggle; open while you're in the section; `tone="admin"` for Admin). `<Sidebar variant="inset">`; header,
  footer and group-separator lines removed; upright wordmark. `components/sidebar-admin-launcher.tsx` deleted.
- `components/app-sidebar-provider.tsx`: wrapper `has-data-[variant=inset]:bg-night`.
- `app/layout.tsx`: `SidebarInset` is `h-svh md:h-[calc(100svh-1rem)] md:ring-1 md:ring-border/60`.
- `app/(app)/layout.tsx`: page scroller drops its scrollbar gutter when a page has its own `[data-page-scroll]`.
- `components/page-header.tsx`: `data-page-header`; `app/globals.css`: the header's bottom line appears once
  the page scrolls (a scroll-driven animation on the innermost `[data-page-scroll]`), and the light-mode rail
  glow moved to `sidebar-container`.
- `app/(app)/docs/layout.tsx`: pager bar pinned at the bottom (h-16); `/docs/schemas` is sized to the screen;
  `features/docs/components/schema-browser.tsx` + `schema-table.tsx` (`fillsHeight` / `scrollsBody`).
- Fitted pages: `images`, `faces` (paged mode; their search controllers take `pageSize`. Infinite mode uses the same
  card widths via `columnsThatFit`, `VirtualizedGrid` takes `columns` and `hooks/use-responsive-columns.ts` is
  deleted; the chosen mode is remembered per page in localStorage; the mode switch is a ∞ / pages button pair), `persons`,
  `organizations`, `events` (table view; its selection actions moved into the footer), `datasets`
  (`DataTable` gained `showPagination` and `maxBodyHeight={null}`; `onLimitChange` is optional), and
  `entities` (`PageFooterSlot`; `EntityBrowser`, `EntityVerifyList`, `EmailSignaturesQueue` and
  `IdentityDocumentsQueue` fit; `NameResolutionQueue` keeps 25 a page and scrolls, because its cards vary in
  height). The list hooks they use gained an `enabled` argument where they lacked one.

## Config, services, dependencies
None.

## Order
1. Copy `use-fit-page.ts` and `page-footer-bar.tsx`.
2. Sidebar and frame (sidebar, provider, root layout, globals.css, page header).
3. One page at a time: make its root `flex h-full flex-col`, put the results in a `min-h-0 flex-1` region with
   the hook's ref, hold the query until `pageSize` is defined, and render `PagedFooter` as the root's last
   child.

## Check it works
On each fitted page, the results region has no overflow (`scrollHeight == clientHeight`), and the pager bar's
top and bottom match the sidebar footer's. Resize the window: the page size changes once the resize settles
(after about 200 ms) and the first item stays on screen.

## Gotchas
- The fitted region's own content must never change its size, or the page size changes, the page refetches,
  and the content changes again. Keep selection bars out of the layout (`FloatAboveFooter`, or the footer's
  `extra`), and render anything conditional (type counts) above the region regardless of the list's state.
- Item heights are measured constants next to each `useFitPage` call (for example a person card is its width
  plus 109px). Re-measure when a card or row changes. If a constant comes out short, the region scrolls rather
  than clipping.
- `useFitPage` returns a pair. Returning `{ ref, ... }` makes the React hooks lint treat every field as a ref.
