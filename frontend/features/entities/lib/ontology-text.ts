import type { EntityType, OntologyRelationship } from "@/features/entities/types";

/**
 * The first sentence of an ontology description, without code spans or asides: what an
 * analyst needs. The full text stays on the ontology page.
 */
export function plainDescription(description: string): string {
  return (description.split(/(?<=\.)\s/)[0] ?? description)
    .replace(/`[^`]*`/g, "")
    .replace(/\s*\([^)]*\)/g, "")
    .replace(/\s+/g, " ")
    .replace(/\s+([.,;])/g, "$1")
    .trim();
}

/** Where the ontology page explains one relationship type. */
export const ontologyHref = (relationshipType?: string) =>
  relationshipType ? `/docs/ontology#${relationshipType}` : "/docs/ontology";

/** The ontology's spec for one attribute an edge type carries (`role` on `employedBy` = job title). */
export const edgeAttribute = (relationship: OntologyRelationship | undefined, name: string) =>
  relationship?.attributes.find((a) => a.name === name);

/** The `role` an edge of this type takes into `dstType`: none for `memberOf` into anything but a group. */
export const edgeRole = (relationship: OntologyRelationship | undefined, dstType: EntityType | null | undefined) =>
  relationship?.relationshipType === "memberOf" && dstType !== "group"
    ? undefined
    : edgeAttribute(relationship, "role");
