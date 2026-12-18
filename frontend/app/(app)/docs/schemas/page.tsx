"use client";

import { DocsIntro } from "@/features/docs/components/docs-intro";
import { SchemaBrowser } from "@/features/docs/components/schema-browser";
import { usePageSearchParams, type PageSearchParams } from "@/hooks/use-page-search-params";

export default function DocsSchemasPage({ searchParams }: { searchParams: PageSearchParams }) {
  const params = usePageSearchParams(searchParams);
  return (
    <>
      <DocsIntro title="Schemas">
        <p>
          The shapes a dataset decomposes into, read live from the API: every field, its type and its description come
          from the Pydantic models every service shares, so this is always the version running. Expand an object, list
          or enum to see what is inside; <span className="font-mono text-xs text-annotation">amber keys</span> are model
          output (embeddings, scores, confidences), and <span className="text-destructive">*</span> marks a required
          field.
        </p>
      </DocsIntro>
      <SchemaBrowser initialSchema={params.get("schema") ?? undefined} />
    </>
  );
}
