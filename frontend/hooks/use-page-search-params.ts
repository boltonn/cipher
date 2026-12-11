import { use, useMemo } from "react";

/** A page's `searchParams` prop (Next.js App Router). */
export type PageSearchParams = Promise<Record<string, string | string[] | undefined>>;

/**
 * The page's URL parameters as `URLSearchParams`, read from the `searchParams` page prop.
 *
 * Prefer this over `useSearchParams()` on a static route: the prop makes the page render on request
 * with its parameters, so there is no Suspense boundary and no blank prerendered shell before
 * hydration. Read it once to seed initial state (deep links); it is not a live URL subscription.
 */
export function usePageSearchParams(searchParams: PageSearchParams): URLSearchParams {
  const record = use(searchParams);
  return useMemo(() => {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(record)) {
      for (const item of Array.isArray(value) ? value : [value]) {
        if (item !== undefined) params.append(key, item);
      }
    }
    return params;
  }, [record]);
}
