"use client";

import { MessageResponse } from "@/components/ai-elements/message";
import {
  CARD_GUESS,
  CARD_WIDTH,
  type CitationSource,
  EASE_OUT,
  Monogram,
  type Preview,
  siteTints,
  usePreview,
} from "@/components/kokonutui/ai-citations";
import { cn } from "@/lib/utils";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { createContext, type ComponentProps, useContext, useId, useLayoutEffect, useRef, useState } from "react";
import { citationKey, type ChatCitation } from "../types";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
/** "(File: <id>)", "(Files: `<id>`, `<id>`)", "(source <id>)" -- the label, the ids, the parentheses. */
const ID_GROUP = new RegExp(`\\s*\\((?:[A-Za-z ]{0,12}:?\\s*)((?:\`?${UUID}\`?[,;\\s]*(?:and\\s+)?)+)\\)`, "gi");
const LONE_ID = new RegExp(`\`?(${UUID})\`?`, "gi");
const ANY_ID = new RegExp(UUID, "gi");
const CITE_HREF = "#cite-";

const KIND_LABELS: Record<string, string> = {
  email: "Email",
  document: "Document",
  entity: "Entity",
  person: "Person",
};

function kindOf(citation: ChatCitation): string {
  return citation.filetypeGroup ?? citation.kind;
}

function asSource(citation: ChatCitation): CitationSource {
  return {
    id: citationKey(citation),
    title: citation.displayName,
    url: "",
    site: shortName(citation),
    snippet: citation.snippet,
  };
}

/** What the chip says, like a site name: an email's sender, else the source's own name. */
function shortName(citation: ChatCitation): string {
  const sender = citation.sentFrom?.split("<")[0].replace(/"/g, "").trim();
  if (sender) return sender;
  const address = citation.sentFrom?.match(/<([^>]+)>/)?.[1] ?? citation.sentFrom;
  return address?.split("@")[0] ?? citation.displayName;
}

/** Where each id the model might write points: its position in the numbered sources. */
function indexIds(sources: ChatCitation[]): Map<string, number> {
  const index = new Map<string, number>();
  sources.forEach((citation, i) => {
    for (const id of [citation.fileId, citation.targetId, citation.chunkId]) {
      if (id && !index.has(id.toLowerCase())) index.set(id.toLowerCase(), i);
    }
  });
  return index;
}

/** One chip for the sources these ids name (none for ids that aren't sources -- they're dropped). */
function chipFor(ids: string[], index: Map<string, number>): string {
  const found = [...new Set(ids.flatMap((id) => index.get(id.toLowerCase()) ?? []))];
  return found.length ? ` [cite](${CITE_HREF}${found.join("-")})` : "";
}

/** The answer's markdown with the ids the model wrote turned into citation links. */
export function linkCitedIds(text: string, sources: ChatCitation[]): string {
  const index = indexIds(sources);
  return text
    .replace(ID_GROUP, (_, ids: string) => chipFor(ids.match(ANY_ID) ?? [], index))
    .replace(LONE_ID, (_, id: string) => chipFor([id], index));
}

interface CiteContextValue {
  sources: ChatCitation[];
  tints: Map<string, string>;
  activeKey: string | null;
  show: (positions: number[], chip: HTMLElement, immediate?: boolean) => void;
  hide: (immediate?: boolean) => void;
  onOpen: (citation: ChatCitation) => void;
  previewId: string;
}

const CiteContext = createContext<CiteContextValue | null>(null);

/** Renders `[cite](#cite-1-3)` links as Kokonut citation chips; every other link as usual. */
function CiteLink({ href, children, ...props }: ComponentProps<"a">) {
  const context = useContext(CiteContext);
  if (!context || !href?.startsWith(CITE_HREF)) {
    return (
      <a href={href} {...props}>
        {children}
      </a>
    );
  }
  const positions = href
    .slice(CITE_HREF.length)
    .split("-")
    .map(Number)
    .filter((n) => context.sources[n]);
  const cited = positions.map((n) => context.sources[n]);
  if (cited.length === 0) return null;
  const first = cited[0];
  const key = positions.join("-");
  const active = context.activeKey === key;
  return (
    <button
      type="button"
      data-citation-chip=""
      aria-describedby={active ? context.previewId : undefined}
      aria-label={`Sources ${positions.map((n) => n + 1).join(", ")}: ${cited.map((c) => c.displayName).join("; ")}`}
      className={cn(
        "ml-0.5 inline-flex h-5 max-w-40 translate-y-[-1px] items-center gap-1 rounded-full py-0 pr-1.5 pl-0.5 align-middle text-[11px] font-medium outline-hidden transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-ring/50",
        active
          ? "bg-foreground text-background"
          : "bg-muted text-muted-foreground hover:bg-muted-foreground/20 hover:text-foreground"
      )}
      onClick={() => context.onOpen(first)}
      onFocus={(event) => context.show(positions, event.currentTarget, true)}
      onBlur={() => context.hide(true)}
      onPointerEnter={(event) => event.pointerType === "mouse" && context.show(positions, event.currentTarget)}
      onPointerLeave={(event) => event.pointerType === "mouse" && context.hide()}
    >
      <Monogram className="size-4 rounded-full" source={asSource(first)} tint={context.tints.get(shortName(first))} />
      <span className="truncate">{shortName(first)}</span>
      {cited.length > 1 && <span className="shrink-0 opacity-60">+{cited.length - 1}</span>}
    </button>
  );
}

const MARKDOWN_COMPONENTS = { a: CiteLink };

interface CitedAnswerProps {
  text: string;
  /** The reply's sources, numbered as in the Sources row (actions left out). */
  sources: ChatCitation[];
  onOpen: (citation: ChatCitation) => void;
}

/**
 * The assistant's answer as markdown, with Kokonut's inline citation chips wherever it names a
 * source (the model writes ids; they become chips). One preview glides between chips on hover;
 * a click opens the source.
 */
export function CitedAnswer({ text, sources, onOpen }: CitedAnswerProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const cardHeight = useRef(CARD_GUESS);
  const previewId = useId();
  const { preview, warm, show, hide } = usePreview();
  const [positions, setPositions] = useState<number[]>([]);

  useLayoutEffect(() => {
    if (preview && cardRef.current) cardHeight.current = cardRef.current.offsetHeight;
  });

  const place = (positions: number[], chip: HTMLElement): Preview => {
    const root = rootRef.current?.getBoundingClientRect();
    const rect = chip.getBoundingClientRect();
    const width = Math.min(CARD_WIDTH, root?.width ?? CARD_WIDTH);
    const left = rect.left - (root?.left ?? 0) + rect.width / 2 - width / 2;
    const max = (root?.width ?? width) - width;
    const below = rect.top < cardHeight.current + 16;
    return {
      part: positions[0] * 1000 + positions.length,
      x: Math.min(Math.max(0, left), Math.max(0, max)),
      y: below ? rect.bottom - (root?.top ?? 0) + 8 : rect.top - (root?.top ?? 0) - 8,
      below,
      width,
    };
  };

  const shown = positions.map((n) => sources[n]).filter(Boolean);
  const tints = siteTints(sources.map(asSource));
  const value: CiteContextValue = {
    tints,
    sources,
    activeKey: preview ? positions.join("-") : null,
    show: (at, chip, immediate) => {
      setPositions(at);
      show(place(at, chip), immediate);
    },
    hide,
    onOpen,
    previewId,
  };

  return (
    <MotionConfig reducedMotion="user">
      <CiteContext.Provider value={value}>
        <div ref={rootRef} className="relative">
          <MessageResponse components={MARKDOWN_COMPONENTS}>{linkCitedIds(text, sources)}</MessageResponse>
          <AnimatePresence>
            {preview && shown.length > 0 && (
              <motion.div
                id={previewId}
                role="tooltip"
                className="pointer-events-none absolute top-0 left-0 z-20"
                initial={{ opacity: 0, scale: 0.97, x: preview.x, y: preview.y }}
                animate={{ opacity: 1, scale: 1, x: preview.x, y: preview.y }}
                exit={{ opacity: 0, scale: 0.97, transition: { duration: 0.1, ease: EASE_OUT } }}
                style={{
                  transformOrigin: "50% 0%",
                  width: preview.width,
                }}
                transition={{
                  opacity: { duration: 0.14, ease: EASE_OUT },
                  scale: { duration: 0.14, ease: EASE_OUT },
                  x: warm ? { duration: 0.22, ease: EASE_OUT } : { duration: 0 },
                  y: warm ? { duration: 0.22, ease: EASE_OUT } : { duration: 0 },
                }}
              >
                <div
                  ref={cardRef}
                  className={cn(
                    "rounded-xl bg-popover p-1 shadow-[0_8px_24px_-8px_rgb(0_0_0/0.4)] ring-1 ring-border",
                    !preview.below && "-translate-y-full"
                  )}
                >
                  <AnimatePresence initial={false} mode="popLayout">
                    <motion.div
                      key={preview.part}
                      initial={{ opacity: 0, filter: "blur(2px)" }}
                      animate={{ opacity: 1, filter: "blur(0px)" }}
                      exit={{ opacity: 0, filter: "blur(2px)" }}
                      transition={{ duration: 0.16, ease: EASE_OUT }}
                    >
                      {shown.map((citation, i) => (
                        <div key={citationKey(citation)} className="rounded-lg p-2.5">
                          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                            <Monogram source={asSource(citation)} tint={tints.get(shortName(citation))} />
                            <span className="truncate">
                              {KIND_LABELS[kindOf(citation)] ?? "Source"} · {shortName(citation)}
                            </span>
                            <span className="ml-auto shrink-0 tabular-nums">{positions[i] + 1}</span>
                          </div>
                          <p className="mt-1.5 text-sm leading-snug font-medium text-popover-foreground">
                            {citation.displayName}
                          </p>
                          {citation.snippet && (
                            <p className="mt-1 line-clamp-3 text-xs leading-relaxed text-muted-foreground">
                              {citation.snippet}
                            </p>
                          )}
                        </div>
                      ))}
                    </motion.div>
                  </AnimatePresence>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </CiteContext.Provider>
    </MotionConfig>
  );
}
