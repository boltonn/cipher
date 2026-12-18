"use client";

import { PageError, PageLoading } from "@/components/page-loading";
import { Badge } from "@/components/ui/badge";
import { DocsIntro } from "@/features/docs/components/docs-intro";
import { OntologyReference } from "@/features/entities/components/ontology-reference";
import { useOntology } from "@/features/entities/hooks/use-entities";
import Link from "next/link";

export default function OntologyPage() {
  const ontology = useOntology();
  return (
    <>
      <DocsIntro title="Ontology">
        <p>
          What CIPHER turns a dataset into: <span className="text-foreground">entities</span>, and the typed{" "}
          <span className="text-foreground">relationships</span> between them. Every entity is a thin node (the{" "}
          <Link href="/docs/schemas" className="font-mono text-xs text-primary hover:underline">
            Entity
          </Link>{" "}
          schema) plus one detail row for its type. Each relationship type has one meaning, the entity types it can
          join, and a worked example.
        </p>
        <p>
          A{" "}
          <Badge variant="outline" className="border-annotation/40 bg-annotation/10 text-[11px] text-annotation">
            mention
          </Badge>{" "}
          is evidence that an entity has one attribute value — <span className="font-mono text-xs">phone number</span> →{" "}
          <span className="font-mono text-xs text-foreground">selector.value</span>,{" "}
          <span className="font-mono text-xs">a name</span> →{" "}
          <span className="font-mono text-xs text-foreground">person.name</span>,{" "}
          <span className="font-mono text-xs">an address</span> →{" "}
          <span className="font-mono text-xs text-foreground">location.address</span> — anchored at a span in a
          document, image, or structured field. Not every mention resolves to an entity: a bare place or facility name
          with no coordinates stays unresolved until it is geolocated. How names become entities:{" "}
          <Link href="/entities/resolution-guide" className="text-primary hover:underline">
            resolution guide
          </Link>
          .
        </p>
      </DocsIntro>
      {ontology.isPending ? (
        <PageLoading label="Loading the ontology" />
      ) : ontology.isError ? (
        <PageError title="Couldn’t load the ontology" onRetry={() => ontology.refetch()} />
      ) : (
        <OntologyReference ontology={ontology.data} />
      )}
    </>
  );
}
