"use client";

import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import {
  Carousel,
  type CarouselApi,
  CarouselContent,
  CarouselItem,
  CarouselNext,
  CarouselPrevious,
} from "@/components/ui/carousel";
import { featureChipClass } from "@/features/entities/components/resolution-feature-chip";
import { SignalGlossaryList } from "@/features/entities/components/resolution-signal-glossary";
import { RESOLUTION_FEATURE_META } from "@/features/entities/lib/resolution-features";
import { cn } from "@/lib/utils";
import { ArrowLeft, ArrowRight, Check, FileText, Sparkles, User, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";

const RESOLUTION_TERMS: [string, string][] = [
  ["Mention", "One occurrence of a name or identifier in a file — “Dell” in one email’s From header."],
  [
    "Name group",
    "Every unresolved mention of one name, counted together — “dell”: 639 mentions. One decision covers all of them.",
  ],
  ["Entity", "The single record for the real person, organization, location or identifier that mentions point at."],
  ["Auto-created entity", "An entity the resolver made for a name that matched nothing. Check it on the Verify tab."],
  [
    "Verify",
    "Keep an auto-created entity as a real one. Edit fixes its name. Each row lists the entities it may duplicate: merge folds it in (its name becomes an alias), keep apart says they differ.",
  ],
  [
    "Resolution",
    "A suggestion that a name group is a given entity, scored by the resolver, waiting for your decision.",
  ],
  [
    "Accept / Reject",
    "Take the suggested resolution (all the name’s mentions resolve to that entity) or say it is wrong.",
  ],
  ["Create new entity", "Make a new person, organization or location from the name group and resolve it there."],
  ["Not an entity", "Discard the name group — a slogan, a greeting, parser junk."],
];

/* --- little mock primitives, styled like the real Resolve UI ------------------ */

function NameChip({ children }: { children: ReactNode }) {
  return <span className="rounded bg-annotation/15 px-1 font-mono text-[11px] text-foreground">{children}</span>;
}

function Chip({ children, conflict }: { children: ReactNode; conflict?: boolean }) {
  return <span className={featureChipClass(conflict)}>{children}</span>;
}

function MiniCandidate({
  name,
  score,
  Icon,
  chips,
  dim,
}: {
  name: string;
  score: string;
  Icon: typeof User;
  chips: { label: string; conflict?: boolean }[];
  dim?: boolean;
}) {
  return (
    <div className={cn("rounded-lg border border-border/60 p-2", dim && "opacity-50")}>
      <div className="flex items-center gap-2 text-xs">
        <Icon size={13} className="shrink-0 text-sky-600 dark:text-sky-400" />
        <span className="font-medium">{name}</span>
        <span className="text-[11px] uppercase tracking-wide text-muted-foreground/70">entity</span>
        <span className="ml-auto text-[11px] tabular-nums text-muted-foreground">{score}</span>
      </div>
      <div className="mt-1.5 flex flex-wrap gap-1">
        {chips.map((c) => (
          <Chip key={c.label} conflict={c.conflict}>
            {c.label}
          </Chip>
        ))}
      </div>
    </div>
  );
}

/* --- slides ---------------------------------------------------------------- */

const SLIDES: { title: string; body: ReactNode }[] = [
  {
    title: "Three words: mention, name group, entity",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>
          A <b className="text-foreground">mention</b> is one occurrence of a name in the evidence — a{" "}
          <code>From:</code> line, a signature, a sentence. Extraction produces thousands of them and none are tied to
          anyone yet.
        </p>
        <p>
          Every mention of the same spelling is bucketed into a <b className="text-foreground">name group</b>:{" "}
          <NameChip>Greg Wexley</NameChip> across 4,493 emails is <i>one</i> group.
        </p>
        <p>
          An <b className="text-foreground">entity</b> is the single record for the real person / organization /
          location that mentions point at. <b className="text-foreground">Resolving</b> a name group means deciding
          which entity it is — accepting a suggested resolution, picking another entity, or creating a new one.
        </p>
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-muted/30 p-3">
          <span className="flex items-center gap-1 text-[11px]">
            <FileText size={12} className="text-muted-foreground" /> 4,493 mentions
          </span>
          <ArrowRight size={12} className="text-muted-foreground/50" />
          <NameChip>Greg Wexley</NameChip>
          <ArrowRight size={12} className="text-muted-foreground/50" />
          <span className="flex items-center gap-1 text-[11px]">
            <User size={12} className="text-sky-600 dark:text-sky-400" /> entity “Greg W”
          </span>
        </div>
      </div>
    ),
  },
  {
    title: "Step 1 — Extraction makes mentions",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>
          Names and identifiers are pulled from email headers (<code>From / To / Cc / Bcc</code>), signatures, contact
          cards, and body text. Email addresses and phone numbers become <b className="text-foreground">selector</b>{" "}
          entities; the display names beside them become unresolved <b className="text-foreground">name</b> mentions.
        </p>
        <p>Nothing is a person or an organisation yet — a header name is genuinely ambiguous between the two.</p>
        <div className="rounded-lg border border-border bg-muted/30 p-3 font-mono text-[11px] text-muted-foreground">
          From: &quot;Greg Wexley&quot; &lt;wexley213@yahoo.com&gt;
          <div className="mt-1 flex flex-wrap gap-1.5">
            <Chip>name mention · “Greg Wexley”</Chip>
            <Chip>selector · wexley213@yahoo.com</Chip>
          </div>
        </div>
      </div>
    ),
  },
  {
    title: "Step 2 — Blocking and scoring",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>
          For each name group the resolver gathers a short list of existing entities that <i>could</i> be a match (same
          address, same or similar name, a name-key hit) and scores each one. Every score is a sum of explainable
          signals — the chips you see on the cards:
        </p>
        <div className="flex flex-wrap gap-1">
          {Object.values(RESOLUTION_FEATURE_META).map((m) => (
            <Chip key={m.label}>{m.label}</Chip>
          ))}
        </div>
        <p>
          Positive signals add to the score; a <span className="text-destructive">conflict</span> (person vs
          organisation, a date-of-birth clash, same surname but a clearly different first name){" "}
          <b className="text-foreground">vetoes</b> that candidate outright.
        </p>
      </div>
    ),
  },
  {
    title: "Step 3 — Where each name group lands",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>The score decides what happens to a name group:</p>
        <ul className="space-y-2">
          <li className="rounded-lg border border-border/60 p-2">
            <span className="inline-flex items-center gap-1 font-medium text-foreground">
              <Sparkles size={11} className="text-annotation" /> Resolved automatically
            </span>{" "}
            — one safe rule only: an exact shared identifier on a structured field <i>plus</i> a real name match, with a
            clear margin over any runner-up. Tagged “auto”; you can undo it.
          </li>
          <li className="rounded-lg border border-border/60 p-2">
            <span className="font-medium text-foreground">Suggested resolution</span> — plausible entities, not safe
            enough to apply alone. The name waits in the <b className="text-foreground">Resolve</b> tab with those
            suggestions.
          </li>
          <li className="rounded-lg border border-border/60 p-2">
            <span className="inline-flex items-center gap-1 font-medium text-foreground">
              <Sparkles size={11} className="text-annotation" /> Auto-created entity
            </span>{" "}
            — nothing matched, but the name was typed (e.g. an organization found by the language model) and common
            enough. The resolver creates an entity for it; you check it on the <b className="text-foreground">Verify</b>{" "}
            tab.
          </li>
          <li className="rounded-lg border border-border/60 p-2">
            <span className="font-medium text-foreground">No suggestion</span> — nothing matched and too little to go
            on. The name waits in the <b className="text-foreground">Resolve</b> tab for you to create an entity or
            discard it.
          </li>
        </ul>
      </div>
    ),
  },
  {
    title: "One name, one decision",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>
          The data spells the same thing many ways — “Corvana”, “Corvana&apos;s”, “Corvana (no reply)”, “Corvana, Inc.”,
          and the language model may call it a person in one email and an organization in the next. The resolver treats
          all of these as <b className="text-foreground">one name</b> and decides once:
        </p>
        <ul className="space-y-1.5">
          <li>
            Auto-created copies of the same name and type are folded into one entity, and new mentions of the name
            attach to it.
          </li>
          <li>
            The same name as a person <i>and</i> an organization is asked on the{" "}
            <b className="text-foreground">Verify</b> tab: merge or keep apart.
          </li>
          <li>
            Only a <b className="text-foreground">verified</b> entity is never assumed from the name alone — two real
            people can share one.
          </li>
        </ul>
      </div>
    ),
  },
  {
    title: "The Verify tab — check auto-created entities first",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>
          Auto-created entities are real records holding their names&apos; mentions, but nobody has checked them. Start
          with the biggest — more names will resolve to them.
        </p>
        <ul className="space-y-1.5">
          <li>
            <b className="text-foreground">Verify</b> — it&apos;s right; keep it as a real entity.
          </li>
          <li>
            <b className="text-foreground">Edit</b> — fix its name or type (“dell” → “Dell”).
          </li>
          <li>
            <b className="text-foreground">May be the same as …</b> — the resolver found another entity it may repeat
            (“Sam Whitlock” / “Samuel Whitlock”). <b className="text-foreground">Merge</b> folds it in — its mentions
            move over and its name becomes an alias; <b className="text-foreground">Keep apart</b> says they differ.
          </li>
          <li>
            <b className="text-foreground">Also auto-created as …</b> — the same name was made as two types (“Corvana”
            the person and the organization). Pick the type it really is and the two become one entity of that type;{" "}
            <b className="text-foreground">Both</b> says the name really is shared.
          </li>
        </ul>
      </div>
    ),
  },
  {
    title: "The Resolve tab — one decision per name group",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>
          Each card is one name group: the amber box is the <b className="text-foreground">name</b>, the rows beneath
          are <b className="text-foreground">suggested resolutions</b> — entities it might be, best first.
        </p>
        <div className="rounded-xl border border-border p-3">
          <div className="mb-2 flex items-center gap-2">
            <NameChip>Greg Wexley</NameChip>
            <span className="text-[11px] text-muted-foreground">14,856 mentions · 4,493 files</span>
          </div>
          <div className="space-y-1.5">
            <MiniCandidate
              name="Greg W"
              score="0.99"
              Icon={User}
              chips={[
                { label: "shared identifier +6.0" },
                { label: "name parts +1.2" },
                { label: "co-mentioned +1.2" },
              ]}
            />
            <MiniCandidate
              name="Theodore Wexley"
              score="—"
              Icon={User}
              dim
              chips={[{ label: "shared identifier" }, { label: "name parts", conflict: true }]}
            />
          </div>
        </div>
        <ul className="space-y-1.5">
          <li>
            <span className="inline-flex items-center gap-1 font-medium text-foreground">
              <Check size={11} /> Accept
            </span>{" "}
            → resolves <i>every</i> mention of “Greg Wexley” to that entity.
          </li>
          <li>
            <span className="inline-flex items-center gap-1 font-medium text-foreground">
              <X size={11} /> Reject
            </span>{" "}
            → that suggestion is wrong; the name stays open for another decision.
          </li>
          <li>
            <b className="text-foreground">Link to existing entity…</b> → search every entity, as on the Entities tab
            (the suggestions are listed first), and resolve the name to the one you pick.
          </li>
          <li>
            <b className="text-foreground">New entity:</b> person / organization / location → a new entity from the
            name, with all its mentions.
          </li>
          <li>
            <b className="text-foreground">Ambiguous</b> → the name could be several entities (a surname two people
            share). It leaves the queue unresolved; find it again from the “set aside as ambiguous” link.
          </li>
          <li>
            <b className="text-foreground">Not an entity</b> → discard the name (a slogan, a greeting, parser junk).
          </li>
          <li>
            <b className="text-foreground">Accept N clear matches</b> accepts every top suggestion on the page that
            scores ≥ 0.95, has no conflict, and points at a verified entity.
          </li>
        </ul>
      </div>
    ),
  },
  {
    title: "After resolution",
    body: (
      <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
        <p>Once a name group is resolved:</p>
        <ul className="space-y-1.5">
          <li>Its mentions now point at the entity and show on the entity dossier.</li>
          <li>
            Graph edges get built — <code>has_selector</code> (person ↔ address), <code>emailed</code> (who emailed
            whom).
          </li>
          <li>
            Auto-attached rows carry a{" "}
            <span className="inline-flex items-center gap-0.5 text-annotation">
              <Sparkles size={9} /> auto
            </span>{" "}
            tag and can be reverted.
          </li>
          <li>
            Every Accept / Reject you make is kept as labelled training data — it&apos;s what re-tunes the signal
            weights over time.
          </li>
        </ul>
      </div>
    ),
  },
];

export default function ResolutionGuidePage() {
  const [api, setApi] = useState<CarouselApi>();
  const [current, setCurrent] = useState(0);

  useEffect(() => {
    if (!api) return;
    const onSelect = () => setCurrent(api.selectedScrollSnap());
    api.on("select", onSelect).on("reInit", onSelect);
    return () => {
      api.off("select", onSelect).off("reInit", onSelect);
    };
  }, [api]);

  return (
    <div className="mx-auto max-w-3xl px-6 pb-16 pt-5">
      <PageHeader>
        <div className="flex min-w-0 items-center gap-1.5 text-xs">
          <Link href="/entities" className="font-mono text-muted-foreground hover:text-primary">
            Entities
          </Link>
          <span className="text-muted-foreground/50">/</span>
          <span className="font-mono text-primary/80">How resolution works</span>
        </div>
      </PageHeader>

      <Link
        href="/entities"
        className="inline-flex w-fit items-center gap-1.5 text-[11px] font-semibold text-primary hover:underline"
      >
        <ArrowLeft size={12} /> Back to entities
      </Link>

      <h1 className="mt-4 text-lg font-semibold">How entity resolution works</h1>
      <p className="mt-1 text-xs text-muted-foreground">
        What the <b>Verify</b> and <b>Resolve</b> tabs do, and what happens when you click. Verify auto-created entities
        first, then resolve names to them.
      </p>

      <Carousel setApi={setApi} opts={{ align: "start" }} className="mt-6">
        <CarouselContent>
          {SLIDES.map((s, i) => (
            <CarouselItem key={i}>
              <div className="h-full min-h-72 rounded-xl border border-border bg-card p-5">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Step {i + 1} of {SLIDES.length}
                </p>
                <h2 className="mt-1 text-sm font-semibold">{s.title}</h2>
                <div className="mt-3">{s.body}</div>
              </div>
            </CarouselItem>
          ))}
        </CarouselContent>
        <div className="mt-4 flex items-center justify-between">
          <CarouselPrevious className="static translate-y-0" />
          <div className="flex gap-1.5">
            {SLIDES.map((_, i) => (
              <button
                key={i}
                aria-label={`Go to step ${i + 1}`}
                onClick={() => api?.scrollTo(i)}
                className={cn(
                  "h-1.5 rounded-full transition-all",
                  i === current ? "w-4 bg-primary" : "w-1.5 bg-border hover:bg-muted-foreground/50"
                )}
              />
            ))}
          </div>
          <CarouselNext className="static translate-y-0" />
        </div>
      </Carousel>

      <h2 className="mt-12 text-sm font-semibold">Words used</h2>
      <p className="mt-1 text-xs text-muted-foreground">
        How extracted names become entities, in the words the Entities page uses.
      </p>
      <dl className="mt-3 divide-y divide-border/60 rounded-xl border border-border">
        {RESOLUTION_TERMS.map(([term, meaning]) => (
          <div key={term} className="flex flex-col gap-1 px-3.5 py-2.5 sm:flex-row sm:gap-4">
            <dt className="text-sm font-medium text-foreground sm:w-48 sm:shrink-0">{term}</dt>
            <dd className="text-sm text-muted-foreground">{meaning}</dd>
          </div>
        ))}
      </dl>

      <h2 className="mt-12 text-sm font-semibold">Signal glossary</h2>
      <p className="mt-1 text-xs text-muted-foreground">
        The chips on every candidate row. Hover one in the queue to see the same text.
      </p>
      <SignalGlossaryList className="mt-3 rounded-xl border border-border" />

      <div className="mt-8 flex flex-wrap gap-2">
        <Button asChild size="sm" variant="outline" className="h-8 text-xs">
          <Link href="/entities">
            Go to the Resolve tab <ArrowRight size={12} className="ml-1" />
          </Link>
        </Button>
      </div>
    </div>
  );
}
