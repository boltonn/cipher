"use client";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useOntology } from "@/features/entities/hooks/use-entities";
import type { EntityType, Ontology, OntologyRelationship, RelationshipType } from "@/features/entities/types";
import { ChevronDown, ExternalLink } from "lucide-react";
import Link from "next/link";

/** Every relationship type the ontology allows between a person and an organization, either direction. */
export function personOrganizationRelationships(ontology: Ontology | undefined): OntologyRelationship[] {
  const joins = (rel: OntologyRelationship, src: EntityType, dst: EntityType) =>
    rel.allowedSrc.includes(src) && rel.allowedDst.includes(dst);
  return (ontology?.relationships ?? []).filter(
    (rel) => joins(rel, "person", "organization") || joins(rel, "organization", "person")
  );
}

/** Filter people on an organization by how they are linked to it, with the ontology's meaning for each type. */
export function RelationshipFilter({
  value,
  onChange,
}: {
  value: RelationshipType[];
  onChange: (value: RelationshipType[]) => void;
}) {
  const { data: ontology } = useOntology();
  const relationships = personOrganizationRelationships(ontology);
  const labelOf = (type: RelationshipType) => relationships.find((rel) => rel.relationshipType === type)?.label ?? type;
  const summary =
    value.length === 0 ? "All relationships" : value.length === 1 ? labelOf(value[0]) : `${value.length} relationships`;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="h-8 gap-1.5 text-xs">
          {summary}
          <ChevronDown size={14} className="text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80">
        <DropdownMenuLabel className="text-xs text-muted-foreground">
          Person ↔ organization relationships
        </DropdownMenuLabel>
        {relationships.map((rel) => (
          <DropdownMenuCheckboxItem
            key={rel.relationshipType}
            checked={value.includes(rel.relationshipType)}
            onSelect={(event) => event.preventDefault()}
            onCheckedChange={(checked) =>
              onChange(
                checked ? [...value, rel.relationshipType] : value.filter((type) => type !== rel.relationshipType)
              )
            }
            className="items-start"
          >
            <span className="flex min-w-0 flex-col gap-0.5">
              <span className="text-xs font-medium">{rel.label}</span>
              <span className="line-clamp-2 text-[11px] text-muted-foreground">{rel.description}</span>
            </span>
          </DropdownMenuCheckboxItem>
        ))}
        <DropdownMenuSeparator />
        {value.length > 0 && (
          <DropdownMenuItem className="text-xs" onSelect={() => onChange([])}>
            Show all relationships
          </DropdownMenuItem>
        )}
        <DropdownMenuItem asChild className="text-xs">
          <Link href="/docs/ontology#relationships">
            <ExternalLink size={12} />
            What each relationship means
          </Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
