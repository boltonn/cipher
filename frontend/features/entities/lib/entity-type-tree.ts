import type { FilterTreeNode } from "@/components/filter-group";
import { ENTITY_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import type { EntityType, SelectorType } from "@/features/entities/types";
import type { MentionTypeFacet } from "@/features/search/types";

/** Rows read "Text mentioning any of: People, Organizations ...", and a submenu's first row "All selectors". */
const PLURAL: Record<string, string> = {
  person: "People",
  organization: "Organizations",
  location: "Locations",
  selector: "Selectors",
  group: "Groups",
  vehicle: "Vehicles",
  event: "Events",
};

/** An entity type in the plural: "People", "Organizations". */
export const entityTypePlural = (type: string) => PLURAL[type] ?? ENTITY_TYPE_META[type as EntityType]?.label ?? type;

/** Entity types as a filter tree, selector types under Selector (Selector ▸ Phone, Email ...), with counts. */
export function entityTypeTree(facets: MentionTypeFacet[]): FilterTreeNode[] {
  const nodes = new Map<string, FilterTreeNode>();
  for (const facet of facets) {
    const meta = ENTITY_TYPE_META[facet.entityType as EntityType];
    const node = nodes.get(facet.entityType) ?? {
      value: facet.entityType,
      label: entityTypePlural(facet.entityType),
      Icon: meta?.Icon,
      count: 0,
      children: [],
    };
    node.count = (node.count ?? 0) + facet.textCount;
    if (facet.selectorType) {
      const selector = SELECTOR_TYPE_META[facet.selectorType as SelectorType];
      node.children?.push({
        value: facet.selectorType,
        label: selector?.label ?? facet.selectorType,
        Icon: selector?.Icon,
        count: facet.textCount,
      });
    }
    nodes.set(facet.entityType, node);
  }
  // a text with a phone and an email counts under each kind, so a sum would overstate the group: no group count
  return [...nodes.values()].map((node) => (node.children?.length ? { ...node, count: undefined } : node));
}
