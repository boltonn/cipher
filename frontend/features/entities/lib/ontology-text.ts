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
