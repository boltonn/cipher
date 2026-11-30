"use client";

import { PageError, PageLoading } from "@/components/page-loading";
import { PageHeader } from "@/components/page-header";
import { OntologyReference } from "@/features/entities/components/ontology-reference";
import { useOntology } from "@/features/entities/hooks/use-entities";
import { Share2 } from "lucide-react";

export default function OntologyPage() {
  const ontology = useOntology();
  return (
    <div className="relative mx-auto max-w-400 px-4 pb-24 pt-5 sm:px-6">
      <PageHeader
        eyebrow="Documentation"
        value="Ontology"
        icon={<Share2 size={14} className="text-primary/80" />}
      />
      <div className="mb-8 max-w-3xl">
        <h1 className="text-2xl font-semibold text-foreground">Ontology</h1>
        <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
          What CIPHER turns a dataset into: entities, and the typed
          relationships between them. Each relationship type has one meaning,
          the entity types it can join, and a worked example.
        </p>
      </div>
      {ontology.isPending ? (
        <PageLoading label="Loading the ontology" />
      ) : ontology.isError ? (
        <PageError
          title="Couldn’t load the ontology"
          onRetry={() => ontology.refetch()}
        />
      ) : (
        <OntologyReference ontology={ontology.data} />
      )}
    </div>
  );
}
