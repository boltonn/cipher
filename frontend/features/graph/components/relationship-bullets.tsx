"use client";

import { useOntology } from "@/features/entities/hooks/use-entities";
import {
  ontologyHref,
  plainDescription,
} from "@/features/entities/lib/ontology-text";
import type { RelationshipType } from "@/features/entities/types";
import { ArrowRight, BookOpen } from "lucide-react";
import Link from "next/link";

/**
 * What each relationship type means, one bullet each: its plain meaning and a worked example
 * from the ontology, with a link to the ontology page. For info buttons on anything that lists
 * relationship types.
 */
export function RelationshipBullets({
  types,
  intro,
  ontologyLink = false,
}: {
  types: RelationshipType[];
  /** a sentence above the bullets */
  intro?: string;
  /** end with a link to the whole ontology -- only where nothing nearby links there already */
  ontologyLink?: boolean;
}) {
  const { data: ontology } = useOntology();
  const specs = types
    .map((t) => ontology?.relationships.find((r) => r.relationshipType === t))
    .filter((spec) => spec !== undefined);

  return (
    <div className="space-y-2">
      {intro && <p>{intro}</p>}
      <ul className="space-y-1.5">
        {specs.map((spec) => {
          const example = spec.examples[0];
          return (
            <li key={spec.relationshipType} className="leading-snug">
              <Link
                href={ontologyHref(spec.relationshipType)}
                target="_blank"
                className="font-semibold text-foreground hover:text-primary hover:underline"
              >
                {spec.label}
              </Link>
              <span className="text-muted-foreground">
                {" "}
                — {plainDescription(spec.description)}
              </span>
              {example && (
                <span className="mt-0.5 flex items-center gap-1 text-[11px] text-muted-foreground/80">
                  e.g. {example.src}
                  <ArrowRight size={10} className="shrink-0" />
                  {example.dst}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {ontologyLink && (
        <Link
          href={ontologyHref()}
          target="_blank"
          className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
        >
          <BookOpen size={11} /> Every relationship, in the ontology
        </Link>
      )}
    </div>
  );
}
