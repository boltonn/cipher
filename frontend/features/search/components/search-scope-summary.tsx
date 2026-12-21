"use client";

import { languageName } from "@/lib/languages";
import { format } from "date-fns";
import { Fragment } from "react";
import { ENTITY_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import type { EntityType, SelectorType } from "@/features/entities/types";
import { filetypeGroupLabel, filetypeLabel } from "@/features/files/lib/filetype-tree";
import { isSearchFiletypeGroup } from "../types";
import type { FoundIn, SearchFilters, SearchMode } from "../types";
import { EntityName, mentionWhere } from "./search-filters-bar";

/** A piece of the summary sentence: plain words, the query, an annotation value, or an entity shown by name. */
type Part =
  | string
  | { kind: "query"; text: string }
  | { kind: "annotation"; text: string }
  | { kind: "entity"; id: string };

/** One clause of the sentence ("sent by Ann or Bob"); clauses are joined with commas. */
type Clause = Part[];

const FOUND_IN_PHRASES: Record<FoundIn, string> = {
  topLevel: "found loose in the dataset",
  emailAttachment: "attached to an email",
  emailInline: "shown inline in an email",
  archiveMember: "unpacked from an archive",
  inDocument: "inside a document",
};

const day = (iso: string) => format(new Date(iso), "MMM d, yyyy");
const entity = (id: string): Part => ({ kind: "entity", id });
const annotation = (text: string): Part => ({ kind: "annotation", text });

/** The Mentions picks: "with a passage that mentions A and B", "mentioning A or “x”", "not mentioning C". */
function mentionClauses(filters: SearchFilters, place: string | false | undefined): (Clause | null)[] {
  const { entityIds = [], mentionValues = [], excludeEntityIds = [], excludeMentionValues = [] } = filters;
  const valuePart = (value: string) => annotation(`“${value}”`);
  const where = place ? [` ${place}`] : [];
  const excluded: Clause | null =
    excludeEntityIds.length || excludeMentionValues.length
      ? [
          "not mentioning ",
          ...listOf<string | { value: string }>(
            [...excludeEntityIds, ...excludeMentionValues.map((value) => ({ value }))],
            "or",
            (item) => (typeof item === "string" ? entity(item) : valuePart(item.value))
          ),
        ]
      : null;
  if (filters.mentionMatch === "any" && entityIds.length + mentionValues.length > 1) {
    const picks = [...entityIds, ...mentionValues.map((value) => ({ value }))];
    return [
      [
        "mentioning ",
        ...listOf<string | { value: string }>(picks, "or", (item) =>
          typeof item === "string" ? entity(item) : valuePart(item.value)
        ),
        ...where,
      ],
      excluded,
    ];
  }
  return [
    entityIds.length ? ["with a passage that mentions ", ...listOf(entityIds, "and", entity)] : null,
    mentionValues.length ? ["with a mention of ", ...listOf(mentionValues, "and", valuePart), ...where] : null,
    excluded,
  ];
}

/** "mentioning a person or a phone number" -- entity types, and selector types within Selector. */
function entityTypeClause(filters: SearchFilters): Clause | null {
  const kinds = [
    ...(filters.entityTypes ?? []).map((type) =>
      type === "selector" ? "an identifier" : (ENTITY_TYPE_META[type as EntityType]?.label ?? type).toLowerCase()
    ),
    ...(filters.selectorTypes ?? []).map((type) => SELECTOR_TYPE_META[type as SelectorType]?.label ?? type),
  ];
  if (!kinds.length) return null;
  return ["mentioning ", ...listOf(kinds, "or", (kind) => annotation(kind))];
}

/** `items` as parts separated by " and " / " or ". */
function listOf<T>(items: T[], joiner: "and" | "or", toPart: (item: T) => Part): Part[] {
  return items.flatMap((item, index) => (index === 0 ? [toPart(item)] : [` ${joiner} `, toPart(item)]));
}

function dateClause(dateFrom?: string, dateTo?: string): Clause | null {
  if (dateFrom && dateTo) return [`dated ${day(dateFrom)} – ${day(dateTo)}`];
  if (dateFrom) return [`dated on or after ${day(dateFrom)}`];
  if (dateTo) return [`dated on or before ${day(dateTo)}`];
  return null;
}

/** "documents or PDF" -- whole groups by name, single filetypes by theirs. */
function kindsOf(groups: string[] = [], filetypes: string[] = []): string {
  return [...groups.map((group) => filetypeGroupLabel(group).toLowerCase()), ...filetypes.map(filetypeLabel)].join(
    " or "
  );
}

function typeClause(filters: SearchFilters, noun: string): Clause | null {
  if (noun !== "file" || !(filters.filetypeGroups?.length || filters.filetypes?.length)) return null;
  return [`of type ${kindsOf(filters.filetypeGroups, filters.filetypes)}`];
}

function attachmentClause(filters: SearchFilters): Clause | null {
  if (filters.hasAttachments === false) return ["without attachments"];
  if (!filters.hasAttachments) return null;
  const kinds = kindsOf(filters.attachmentFiletypeGroups, filters.attachmentFiletypes);
  return [kinds ? `with an attachment of type ${kinds}` : "with attachments"];
}

/** The result noun: one text-bearing filetype group picked whole ("emails"), otherwise "files". */
export function resultNoun(filters: SearchFilters): string {
  const only =
    !filters.filetypes?.length && filters.filetypeGroups?.length === 1 ? filters.filetypeGroups[0] : undefined;
  return isSearchFiletypeGroup(only) ? only : "file";
}

interface SearchScope {
  query: string;
  searchMode: SearchMode;
  filters: SearchFilters;
  /** Who a person filter (from the chat assistant) keeps the results to. */
  about?: string;
}

/** What the result list holds: one clause per active filter, in reading order. */
export function describeSearchScope({ query, searchMode, filters, about }: SearchScope): Clause[] {
  const { sentFrom = [], sentTo = [] } = filters;
  const marked = [...(filters.messageStates ?? []), ...(filters.sourceTags ?? [])];
  const notMarked = [...(filters.excludeMessageStates ?? []), ...(filters.excludeSourceTags ?? [])];
  const mentionPlace = filters.mentionProvenance && mentionWhere(filters.mentionProvenance).label.toLowerCase();

  const clauses: (Clause | null)[] = [
    query ? ["matching ", { kind: "query", text: `“${query}”` }, ` (${searchMode})`] : null,
    about ? ["about ", annotation(about)] : null,
    ...mentionClauses(filters, mentionPlace),
    ...(filters.entityGroups ?? []).map((group): Clause => ["mentioning ", ...listOf(group, "or", entity)]),
    entityTypeClause(filters),
    sentFrom.length ? ["sent by ", ...listOf(sentFrom, "or", entity)] : null,
    sentTo.length ? ["sent to ", ...listOf(sentTo, "or", entity)] : null,
    filters.participants?.length ? ["involving ", ...listOf(filters.participants, "and", entity)] : null,
    filters.excludeSentFrom?.length ? ["not sent by ", ...listOf(filters.excludeSentFrom, "or", entity)] : null,
    filters.excludeSentTo?.length ? ["not sent to ", ...listOf(filters.excludeSentTo, "or", entity)] : null,
    typeClause(filters, resultNoun(filters)),
    dateClause(filters.dateFrom, filters.dateTo),
    filters.languages?.length ? [`in ${filters.languages.map(languageName).join(" or ")}`] : null,
    attachmentClause(filters),
    filters.foundIn?.length ? [filters.foundIn.map((way) => FOUND_IN_PHRASES[way]).join(" or ")] : null,
    marked.length ? [`marked ${marked.join(" or ")} in the data`] : null,
    notMarked.length ? [`not marked ${notMarked.join(" or ")} in the data`] : null,
  ];
  return clauses.filter((clause): clause is Clause => clause !== null);
}

function PartView({ part }: { part: Part }) {
  if (typeof part === "string") return part;
  if (part.kind === "query") return <span className="font-medium text-foreground">{part.text}</span>;
  return (
    <span className="font-medium text-annotation">
      {part.kind === "entity" ? <EntityName entityId={part.id} /> : part.text}
    </span>
  );
}

interface SearchScopeSummaryProps extends SearchScope {
  /** Exact matching-file count; null when the mode has none (semantic / hybrid rank without a cut-off). */
  total: number | null;
}

/** One plain-language sentence saying exactly what the result list is. */
export function SearchScopeSummary({ query, searchMode, filters, about, total }: SearchScopeSummaryProps) {
  const trimmed = query.trim();
  const noun = resultNoun(filters);
  const clauses = describeSearchScope({ query: trimmed, searchMode, filters, about });
  const narrowedWithoutQuery = !trimmed && (!!filters.entityIds?.length || !!filters.mentionValues?.length || !!about);

  return (
    <p className="px-1 text-xs text-muted-foreground">
      {total === null ? (
        `Closest ${noun}s`
      ) : (
        <>
          <span className="font-semibold text-foreground">{total.toLocaleString()}</span> {noun}
          {total === 1 ? "" : "s"}
        </>
      )}
      {clauses.map((clause, index) => (
        <Fragment key={index}>
          {" "}
          {clause.map((part, partIndex) => (
            <PartView key={partIndex} part={part} />
          ))}
          {index < clauses.length - 1 && ","}
        </Fragment>
      ))}
      {trimmed ? " — best match first." : " — newest first."}
      {narrowedWithoutQuery && " Type a query to search within them."}
    </p>
  );
}
