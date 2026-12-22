"use client";

import { Badge } from "@/components/ui/badge";
import { EntityTypeBadge } from "@/features/entities/components/entity-type-badge";
import { GRAPH_NODE_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import type {
  EntityType,
  GraphNodeType,
  Ontology,
  OntologyEntityType,
  OntologyGroupKind,
  OntologyRelationship,
  RelationshipExample,
  RelationshipType,
} from "@/features/entities/types";
import { RELATIONSHIP_LAYERS } from "@/features/graph/lib/relationship-layers";
import { cn, humanize } from "@/lib/utils";
import {
  ArrowLeftRight,
  ArrowRight,
  Ban,
  Boxes,
  CircleDashed,
  CornerDownRight,
  Scale,
  UsersRound,
  type LucideIcon,
} from "lucide-react";
import { SchemaDialog } from "@/features/docs/components/schema-dialog";
import { SectionTitle } from "@/features/docs/components/section-title";
import Link from "next/link";
import { Fragment, type ReactNode } from "react";

/** `code` spans in ontology descriptions → inline mono. */
function InlineText({ text }: { text: string }) {
  return (
    <>
      {text.split("`").map((part, i) =>
        i % 2 ? (
          <code key={i} className="rounded bg-muted px-1 py-px font-mono text-[0.92em] text-foreground">
            {part}
          </code>
        ) : (
          <Fragment key={i}>{part.replaceAll(" -- ", " — ")}</Fragment>
        )
      )}
    </>
  );
}

function NodeChip({ name, type, className }: { name: string; type: GraphNodeType; className?: string }) {
  const meta = GRAPH_NODE_TYPE_META[type];
  const Icon = meta.Icon;
  return (
    <span
      title={meta.label}
      className={cn(
        "inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
        meta.bgClass,
        meta.borderClass,
        meta.textClass,
        className
      )}
    >
      <Icon size={12} className="shrink-0" />
      <span className="truncate">{name}</span>
    </span>
  );
}

function EdgeArrow({ label, symmetric }: { label: string; symmetric: boolean }) {
  const Glyph = symmetric ? ArrowLeftRight : ArrowRight;
  return (
    <span className="inline-flex shrink-0 items-center gap-1 font-mono text-[11px] text-muted-foreground">
      <span className="h-px w-3 bg-border" />
      {label}
      <Glyph size={12} />
    </span>
  );
}

function ExampleRow({
  example,
  label,
  symmetric,
}: {
  example: RelationshipExample;
  label: string;
  symmetric: boolean;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
      <NodeChip name={example.src} type={example.srcType} />
      <EdgeArrow label={label} symmetric={symmetric} />
      <NodeChip name={example.dst} type={example.dstType} />
      {example.note && <span className="text-xs text-muted-foreground">{example.note}</span>}
    </div>
  );
}

function TypeList({ types }: { types: GraphNodeType[] }) {
  if (types.length === 0) return <Badge variant="outline">event</Badge>;
  return (
    <span className="flex flex-wrap items-center gap-1">
      {types.map((t) => (
        <NodeChip key={t} name={GRAPH_NODE_TYPE_META[t].label} type={t} className="px-2 py-0.5 text-[11px]" />
      ))}
    </span>
  );
}

function Fact({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/40 px-2 py-0.5 text-[11px] text-muted-foreground">
      <Icon size={11} />
      {children}
    </span>
  );
}

function RelationshipCard({ rel }: { rel: OntologyRelationship }) {
  const dst: GraphNodeType[] = rel.allowedDst;
  return (
    <article id={rel.relationshipType} className="scroll-mt-20 rounded-xl border border-border bg-card p-4">
      <header className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <h3 className="text-sm font-semibold text-foreground">{rel.label}</h3>
        <code className="font-mono text-[11px] text-muted-foreground">
          {humanize(rel.relationshipType).toLowerCase().replaceAll(" ", "_")}
        </code>
        {rel.inverseLabel && (
          <span className="text-[11px] text-muted-foreground">reverse: {humanize(rel.inverseLabel).toLowerCase()}</span>
        )}
      </header>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        <TypeList types={rel.allowedSrc} />
        {rel.symmetric ? (
          <ArrowLeftRight size={13} className="text-muted-foreground" />
        ) : (
          <ArrowRight size={13} className="text-muted-foreground" />
        )}
        <TypeList types={dst} />
      </div>
      <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
        <InlineText text={rel.description} />
      </p>
      {rel.examples.length > 0 && (
        <div className="mt-3 space-y-2 rounded-lg bg-muted/30 p-3">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Example</div>
          {rel.examples.map((ex) => (
            <ExampleRow
              key={`${ex.src}-${ex.dst}`}
              example={ex}
              label={rel.label.toLowerCase()}
              symmetric={rel.symmetric}
            />
          ))}
        </div>
      )}
      {rel.attributes.length > 0 && (
        <div className="mt-3">
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            Attributes
          </div>
          <dl className="space-y-1.5 text-xs">
            {rel.attributes.map((a) => (
              <div key={a.name}>
                <dt className="font-medium text-foreground">
                  {a.label}
                  <code className="ml-1.5 font-mono text-[11px] font-normal text-muted-foreground">{a.name}</code>
                </dt>
                <dd className="text-muted-foreground">
                  <InlineText text={a.description} />
                  {" — "}
                  {a.values.length ? a.values.map(humanize).join(", ").toLowerCase() : "free text"}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {(rel.weight || rel.isLowSignal) && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {rel.weight && <Fact icon={Scale}>weight = {rel.weight.replace(" source -> destination", "")}</Fact>}
          {rel.isLowSignal && <Fact icon={CircleDashed}>not walked by default</Fact>}
        </div>
      )}
    </article>
  );
}

/** The API model holding each entity type's detail row, as named on the schemas page. */
const ENTITY_SCHEMA: Record<EntityType, string> = {
  person: "Person",
  organization: "Organization",
  product: "Product",
  location: "Location",
  selector: "Selector",
  group: "Group",
  vehicle: "Vehicle",
  event: "Event",
};

function EntityCard({ entity }: { entity: OntologyEntityType }) {
  return (
    <article id={entity.entityType} className="scroll-mt-20 rounded-xl border border-border bg-card p-4">
      <header className="flex items-center justify-between gap-2">
        <EntityTypeBadge type={entity.entityType} />
        <SchemaDialog name={ENTITY_SCHEMA[entity.entityType]} />
      </header>
      <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
        <InlineText text={entity.description} />
      </p>
      <div className="mt-3 flex flex-wrap gap-1.5">
        {entity.examples.map((ex) => (
          <NodeChip key={ex} name={ex} type={entity.entityType} />
        ))}
      </div>
      <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
        <span className="font-medium text-foreground">Found by: </span>
        {entity.foundBy ? <InlineText text={entity.foundBy} /> : "nothing finds these in the data yet."}
      </p>
      {entity.mentionAttributes.length > 0 && (
        <div className="mt-3">
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            Mention attributes
          </div>
          <div className="flex flex-wrap gap-1">
            {entity.mentionAttributes.map((a) => (
              <code
                key={a}
                className="rounded-md border border-border px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
              >
                {a}
              </code>
            ))}
          </div>
        </div>
      )}
      {entity.selectorTypes.length > 0 && (
        <div className="mt-3">
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            Selectors it can have
          </div>
          <div className="flex flex-wrap gap-1">
            {entity.selectorTypes.map((t) => {
              const { Icon, label } = SELECTOR_TYPE_META[t];
              return (
                <span
                  key={t}
                  className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground"
                >
                  <Icon size={11} />
                  {label}
                </span>
              );
            })}
          </div>
        </div>
      )}
    </article>
  );
}

function GroupKindCard({ groupKind }: { groupKind: OntologyGroupKind }) {
  return (
    <article id={groupKind.kind} className="scroll-mt-20 rounded-xl border border-border bg-card p-4">
      <h3 className="text-sm font-semibold text-foreground">{groupKind.label}</h3>
      <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
        <InlineText text={groupKind.description} />
      </p>
      <div className="mt-3">
        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Who can join
        </div>
        <div className="flex flex-wrap gap-1">
          {groupKind.memberEntityTypes.map((type) => (
            <EntityTypeBadge key={type} type={type} />
          ))}
          {groupKind.memberSelectorTypes.map((type) => {
            const { Icon, label } = SELECTOR_TYPE_META[type];
            return (
              <span
                key={type}
                className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground"
              >
                <Icon size={11} />
                {label}
              </span>
            );
          })}
        </div>
      </div>
      {groupKind.fields.length > 0 && (
        <dl className="mt-3 space-y-1.5 text-xs">
          {groupKind.fields.map((field) => (
            <div key={field.name}>
              <dt className="font-medium text-foreground">
                {humanize(field.name)}
                <span className="ml-1.5 font-normal text-muted-foreground">
                  {field.isRequired ? "required" : "optional"}
                </span>
              </dt>
              <dd className="text-muted-foreground">
                <InlineText text={field.description} />
              </dd>
            </div>
          ))}
        </dl>
      )}
    </article>
  );
}

const ORG_TREE: { name: string; tag: string; depth: number }[] = [
  { name: "Dell", tag: "company", depth: 0 },
  { name: "Dell Technical Division", tag: "division", depth: 1 },
  { name: "Dell Technical Austin", tag: "office", depth: 2 },
  { name: "Dell Financial Services LLC", tag: "subsidiary", depth: 1 },
];

function OrganizationHierarchy() {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <h3 className="text-sm font-semibold text-foreground">Organization hierarchy</h3>
      <p className="mt-1 text-sm text-muted-foreground">
        Every unit is its own organization with its own name, selectors and people. Its tags say what it is; each indent
        is a{" "}
        <a href="#subOrgOf" className="text-primary hover:underline">
          part of
        </a>{" "}
        edge to the unit above. On an organization page the chart is drawn from these, and selecting a unit lists its
        people, with everyone below it included by default.
      </p>
      <div className="mt-3 space-y-1.5">
        {ORG_TREE.map((node) => (
          <div key={node.name} className="flex items-center gap-2" style={{ paddingLeft: `${node.depth * 1.5}rem` }}>
            {node.depth > 0 && <CornerDownRight size={13} className="shrink-0 text-muted-foreground" />}
            <NodeChip name={node.name} type="organization" />
            <span className="font-mono text-[11px] text-muted-foreground">#{node.tag}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function SelectorRollup() {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <h3 className="text-sm font-semibold text-foreground">Communication is between selectors</h3>
      <p className="mt-1 text-sm text-muted-foreground">
        Emails, calls, messages and payments are stored as the data shows them: one address, number or account reached
        another. A person&apos;s communication is their selectors&apos; edges, joined to them by{" "}
        <a href="#hasSelector" className="text-primary hover:underline">
          has selector
        </a>
        . The edges exist before anyone is resolved, and never change when a resolution does. The graph&apos;s{" "}
        <strong>Consolidate selectors</strong> draws each selector with exactly one owner as that owner, so people
        appear connected; shared selectors stay separate.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <NodeChip name="Greg Wexley" type="person" />
        <EdgeArrow label="has selector" symmetric={false} />
        <NodeChip name="gwexley04@gmail.com" type="selector" />
        <EdgeArrow label="emailed" symmetric={false} />
        <NodeChip name="sara@dell.com" type="selector" />
        <span className="font-mono text-[11px] text-muted-foreground">← has selector ─</span>
        <NodeChip name="Sara Karim" type="person" />
      </div>
      <p className="mt-2 text-xs text-muted-foreground">The graph shows this as Greg Wexley → Sara Karim.</p>
    </div>
  );
}

const NOT_EDGES: [string, string][] = [
  ["Same as", "Two entities that are the same thing are merged, never linked."],
  ["Subsidiary of", "A subsidiary is a unit tagged subsidiary, linked by part of."],
  ["Contact of", "Waits for a source that says whose address book it is (a phone extraction, a mailbox export)."],
];

export function OntologyReference({ ontology }: { ontology: Ontology }) {
  const all = [...ontology.relationships, ...ontology.derivedRelationships];
  const byType = new Map(all.map((r) => [r.relationshipType, r]));
  const layered = new Set<RelationshipType>(RELATIONSHIP_LAYERS.flatMap((l) => l.types));
  const reserved = all.filter((r) => !layered.has(r.relationshipType));

  return (
    <div className="space-y-12">
      <nav className="flex flex-wrap gap-1.5">
        {[
          { id: "entity-types", label: "Entity types" },
          { id: "group-kinds", label: "Group kinds" },
          ...RELATIONSHIP_LAYERS.map((l) => ({ id: l.id, label: l.label })),
          { id: "not-edges", label: "Not edge types" },
        ].map((item) => (
          <a
            key={item.id}
            href={`#${item.id}`}
            className="rounded-full border border-border px-3 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
          >
            {item.label}
          </a>
        ))}
      </nav>

      <section>
        <SectionTitle
          id="entity-types"
          icon={Boxes}
          title="Entity types"
          info="The things a dataset is triaged into. Each is a node in the graph plus one detail row."
        />
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {ontology.entities.map((e) => (
            <EntityCard key={e.entityType} entity={e} />
          ))}
        </div>
        <div className="mt-3">
          <OrganizationHierarchy />
        </div>
      </section>

      <section>
        <SectionTitle
          id="group-kinds"
          icon={UsersRound}
          title="Group kinds"
          info="A group is people who belong together without being a formal organization. Each kind says what it needs and who can join; a member can be an owner, an admin or an ordinary member."
        />
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          {ontology.groupKinds.map((groupKind) => (
            <GroupKindCard key={groupKind.kind} groupKind={groupKind} />
          ))}
        </div>
      </section>

      <div id="relationships" className="scroll-mt-20" />
      {RELATIONSHIP_LAYERS.map((layer) => (
        <section key={layer.id}>
          <SectionTitle id={layer.id} icon={layer.icon} title={layer.label} info={layer.info} />
          {layer.id === "interaction" && (
            <div className="mb-3">
              <SelectorRollup />
            </div>
          )}
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {layer.types.flatMap((t) => {
              const rel = byType.get(t);
              return rel ? [<RelationshipCard key={t} rel={rel} />] : [];
            })}
          </div>
        </section>
      ))}

      {reserved.length > 0 && (
        <section>
          <SectionTitle
            id="reserved"
            icon={CircleDashed}
            title="Reserved"
            info="In the ontology, but nothing writes these yet, so they are not drawn in the graph."
          />
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {reserved.map((rel) => (
              <RelationshipCard key={rel.relationshipType} rel={rel} />
            ))}
          </div>
        </section>
      )}

      <section>
        <SectionTitle
          id="not-edges"
          icon={Ban}
          title="Not edge types, on purpose"
          info="Relationships people expect that the ontology covers another way."
        />
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {NOT_EDGES.map(([name, why]) => (
            <div key={name} className="rounded-xl border border-dashed border-border p-4">
              <div className="text-sm font-semibold text-foreground">{name}</div>
              <p className="mt-1 text-sm text-muted-foreground">{why}</p>
            </div>
          ))}
        </div>
      </section>

      <p className="text-xs text-muted-foreground">
        Served by the API from <code className="font-mono">cipher/schemas/graph/ontology.py</code>; the same reference
        is in <code className="font-mono">docs/ontology.md</code>.{" "}
        <Link href="/docs" className="text-primary hover:underline">
          Back to the documentation overview
        </Link>
      </p>
    </div>
  );
}
