"use client";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ENTITY_TYPE_META, SELECTOR_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { EntityHoverCard } from "@/features/entities/components/entity-tooltip-card";
import { useEmailHeaderMentions } from "@/features/entities/hooks/use-mentions";
import type { Mention } from "@/features/entities/types";
import { EmailSignatureButton } from "@/features/email-signatures/components/email-signature-button";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { EmailAddress, EmailBase, MeaningfulHashSource, QuotedBlock } from "../types";
import { EmailConversationRail } from "./email-conversation";
import EmailIframe from "./email-frame";
import { textOffsets } from "@/lib/text-offsets";
import { cn } from "@/lib/utils";
import { useEmailAttachments } from "../hooks/use-email-attachments";
import { AttachmentPane, AttachmentStrip } from "./email-attachments";

const MATCHED_BY: Record<MeaningfulHashSource, string> = {
  messageId: "the same Message-ID header",
  content: "the same sender, To and Cc addresses, send time, subject and opening text (it has no Message-ID)",
};

interface EmailViewerProps {
  email: EmailBase;
  /** The email's file id: shows its conversation beside the message. */
  fileId?: string;
  /** Character range into `email.plain` to highlight and scroll to -- e.g. from a chat
   * citation. Forces the plain-text view: the HTML view renders in a sandboxed iframe
   * with no same-origin access, so the parent can't scroll/highlight inside it. */
  locationTarget?: { startOffset: number; endOffset: number };
  /** Search's entity / mention filter: header names that match are marked. */
  mentionFocus?: MentionFocus;
}

/** What a search is looking for: header names matching any of these entities or mention values are marked. */
export interface MentionFocus {
  entityIds?: string[];
  mentionValues?: string[];
}

/**
 * The email as sent (its HTML). Plain text is shown instead when it has no HTML part, or to highlight a
 * cited passage (the HTML renders in a sandboxed iframe the page can't scroll or mark). The words
 * themselves, with search marks and entities, are the viewer's Text view.
 */
export function EmailViewer({ email, fileId, locationTarget, mentionFocus }: EmailViewerProps) {
  // a citation target highlights in the plain text -- only when there is one (an HTML-only email stays as sent)
  const targetsPlain = !!locationTarget && !!email.plain;
  const [view, setView] = useState<"html" | "plain">(targetsPlain || !email.html ? "plain" : "html");
  const markRef = useRef<HTMLElement>(null);
  // citation offsets count code points; the text indexes UTF-16 (an emoji is two units)
  const offsets = textOffsets(email.plain ?? "");
  const target = locationTarget && {
    start: offsets.toUtf16(locationTarget.startOffset),
    end: offsets.toUtf16(locationTarget.endOffset),
  };

  // A new citation target always jumps to plain text, even if the user had
  // switched to HTML for a previous one -- mirrors search's PreviewPane,
  // which re-targets its preview the moment a new chunk is selected.
  const targetKey = locationTarget ? `${locationTarget.startOffset}-${locationTarget.endOffset}` : undefined;
  const [lastTargetKey, setLastTargetKey] = useState(targetKey);
  const [openAttachmentId, setOpenAttachmentId] = useState<string | null>(null);
  if (targetKey !== lastTargetKey) {
    setLastTargetKey(targetKey);
    if (targetKey) {
      if (email.plain) setView("plain");
      setOpenAttachmentId(null);
    }
  }
  const [lastFileId, setLastFileId] = useState(fileId);
  if (fileId !== lastFileId) {
    setLastFileId(fileId);
    setOpenAttachmentId(null);
  }

  const attachments = useEmailAttachments(fileId);
  const { data: headerMentions } = useEmailHeaderMentions(fileId);
  const headerEntities = headerSlotEntities(headerMentions?.data ?? [], mentionFocus);
  const openIndex = attachments.findIndex((attachment) => attachment.id === openAttachmentId);

  const copies =
    email.copyFileIds?.length && email.metadata.meaningfulHashSource ? (
      <CopiesLink fileIds={email.copyFileIds} matchedBy={MATCHED_BY[email.metadata.meaningfulHashSource]} />
    ) : null;

  useEffect(() => {
    markRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [targetKey]);

  return (
    <div className="h-full flex bg-card">
      {fileId && <EmailConversationRail fileId={fileId} />}
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="shrink-0 border-b border-border bg-muted/30 p-4 text-xs text-foreground space-y-1">
          <div className="flex items-start justify-between gap-4">
            <p className="font-semibold text-sm">{email.metadata.title ?? "(no subject)"}</p>
            <div className="flex shrink-0 items-center gap-2">{fileId && <EmailSignatureButton fileId={fileId} />}</div>
          </div>
          <AddressLine label="From" addresses={[email.metadata.from]} resolved={headerEntities} />
          <AddressLine label="To" addresses={email.metadata.to} resolved={headerEntities} />
          <AddressLine label="Cc" addresses={email.metadata.cc} resolved={headerEntities} />
          <AddressLine label="Bcc" addresses={email.metadata.bcc} resolved={headerEntities} />
          {(email.metadata.dateSent || copies) && (
            <p>
              {email.metadata.dateSent && (
                <>
                  <span className="text-muted-foreground">Date:</span>{" "}
                  {new Date(email.metadata.dateSent).toLocaleString()}
                </>
              )}
              {email.metadata.dateSent && copies && " · "}
              {copies}
            </p>
          )}
          <AttachmentStrip attachments={attachments} openId={openAttachmentId} onOpen={setOpenAttachmentId} />
        </div>
        <div className="flex-1 min-h-0">
          {openIndex >= 0 ? (
            <AttachmentPane
              file={attachments[openIndex]}
              index={openIndex}
              count={attachments.length}
              onBack={() => setOpenAttachmentId(null)}
              onStep={(offset) => setOpenAttachmentId(attachments[openIndex + offset]?.id ?? null)}
            />
          ) : view === "html" ? (
            <div className="flex h-full flex-col">
              <WebImagesNotice html={email.html} />
              <div className="min-h-0 flex-1">
                <EmailIframe body={email.html || email.plain || ""} />
              </div>
            </div>
          ) : (
            <pre className="h-full overflow-auto p-4 text-xs text-foreground whitespace-pre-wrap break-words font-sans">
              {email.plain ? (
                locationTarget ? (
                  <>
                    {email.plain.slice(0, target?.start)}
                    <mark
                      ref={markRef}
                      className="rounded-[2px] bg-primary/20 text-inherit shadow-[inset_0_0_0_1px_rgba(99,102,241,0.25)]"
                    >
                      {email.plain.slice(target?.start, target?.end)}
                    </mark>
                    {email.plain.slice(target?.end)}
                  </>
                ) : (
                  <QuotedPlainText text={email.plain} blocks={email.metadata.quotedBlocks ?? []} />
                )
              ) : (
                "(no plain-text body)"
              )}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}

/** What one header slot (`header.to[3]`) resolves to: the name's entity and the address's selector. */
interface HeaderSlotEntities {
  nameEntityId?: string;
  selectorId?: string;
  /** A mention in this slot is what the search is looking for. */
  isFocused?: boolean;
}

/** Header mentions by slot. A relayed name (`Ann via List`) resolves on `<slot>.relayed`, standing in for the name. */
function headerSlotEntities(mentions: Mention[], focus?: MentionFocus): Map<string, HeaderSlotEntities> {
  const slots = new Map<string, HeaderSlotEntities>();
  for (const mention of mentions) {
    if (!mention.fieldPath) continue;
    const slot = mention.fieldPath.replace(/\.relayed$/, "");
    const entities = slots.get(slot) ?? {};
    if (
      (mention.entityId && focus?.entityIds?.includes(mention.entityId)) ||
      (mention.normalizedValue && focus?.mentionValues?.includes(mention.normalizedValue))
    )
      entities.isFocused = true;
    slots.set(slot, entities);
    if (!mention.entityId) continue;
    if (mention.selectorType) entities.selectorId = mention.entityId;
    else if (!entities.nameEntityId || mention.fieldPath === slot) entities.nameEntityId = mention.entityId;
    slots.set(slot, entities);
  }
  return slots;
}

/**
 * One header line of people. A name links to the entity it resolves to (else its address's selector), with the
 * entity card and the address on hover; an unresolved name shows its address in a tooltip.
 */
function AddressLine({
  label,
  addresses,
  resolved,
}: {
  label: "From" | "To" | "Cc" | "Bcc";
  addresses: EmailAddress[];
  resolved: Map<string, HeaderSlotEntities>;
}) {
  if (!addresses.length) return null;
  const field = label.toLowerCase();
  return (
    <p>
      <span className="text-muted-foreground">{label}:</span>{" "}
      {addresses.map((address, index) => {
        const { nameEntityId, selectorId, isFocused } =
          resolved.get(field === "from" ? "header.from" : `header.${field}[${index}]`) ?? {};
        const entityId = nameEntityId ?? selectorId;
        const text = address.name || address.value;
        const hasName = !!address.name && address.name !== address.value;
        return (
          <span key={`${address.value}-${index}`}>
            {index > 0 && ", "}
            <span
              className={cn(
                isFocused && "rounded-[2px] bg-primary/20 px-0.5 shadow-[inset_0_0_0_1px_rgba(99,102,241,0.25)]"
              )}
            >
              {entityId ? (
                <EntityHoverCard
                  entityId={entityId}
                  footer={
                    hasName &&
                    entityId !== selectorId && <AddressLink address={address.value} selectorId={selectorId} />
                  }
                >
                  <Link href={`/entities/${entityId}`} className="text-foreground hover:text-primary hover:underline">
                    {text}
                  </Link>
                </EntityHoverCard>
              ) : hasName ? (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <span>{text}</span>
                  </TooltipTrigger>
                  <TooltipContent className="text-xs">{address.value}</TooltipContent>
                </Tooltip>
              ) : (
                text
              )}
            </span>
          </span>
        );
      })}
    </p>
  );
}

/** The address a header name was written with, linked to its selector when it has one. */
function AddressLink({ address, selectorId }: { address: string; selectorId?: string }) {
  const Icon = SELECTOR_TYPE_META.email.Icon;
  return (
    <span className="flex items-center gap-1.5 text-muted-foreground">
      <Icon size={12} className={cn("shrink-0", ENTITY_TYPE_META.selector.textClass)} />
      {selectorId ? (
        <Link href={`/entities/${selectorId}`} className="truncate text-foreground hover:text-primary hover:underline">
          {address}
        </Link>
      ) : (
        <span className="truncate">{address}</span>
      )}
    </span>
  );
}

const QUOTE_DATE_FORMAT: Intl.DateTimeFormatOptions = {
  day: "numeric",
  month: "short",
  year: "numeric",
};

function quoteLabel(block: QuotedBlock): string {
  const from = block.fromName || block.fromAddress;
  const date = block.dateSent && new Date(block.dateSent).toLocaleDateString(undefined, QUOTE_DATE_FORMAT);
  const details = [from && `from ${from}`, date].filter(Boolean).join(", ");
  return `${block.kind === "forward" ? "Show forwarded message" : "Show quoted text"}${details ? ` (${details})` : ""}`;
}

/** Plain text with each quoted block (reply history, forwards) collapsed behind a toggle. */
function QuotedPlainText({ text, blocks }: { text: string; blocks: QuotedBlock[] }) {
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set());
  const offsets = textOffsets(text);
  const toggle = (index: number) =>
    setExpanded((current) => {
      const next = new Set(current);
      if (!next.delete(index)) next.add(index);
      return next;
    });

  let cursor = 0;
  // blank lines around a quote would stack up between the toggles: they're block-level already
  const between = (from: number, to?: number) =>
    text
      .slice(from, to)
      .replace(from > 0 ? /^\s*\n/ : /^$/, "")
      .replace(/\n\s*$/, "");
  const parts: React.ReactNode[] = [];
  blocks.forEach((block, index) => {
    const start = Math.max(offsets.toUtf16(block.startOffset), cursor);
    const end = offsets.toUtf16(block.endOffset);
    if (end <= start) return;
    parts.push(between(cursor, start));
    const isOpen = expanded.has(index);
    parts.push(
      <span key={index} className="block my-1">
        <button
          type="button"
          onClick={() => toggle(index)}
          className="rounded border border-border bg-muted/40 px-2 py-0.5 text-[11px] text-muted-foreground hover:text-foreground"
        >
          {isOpen ? "Hide quoted text" : quoteLabel(block)}
        </button>
        {isOpen && (
          <span className="block border-l-2 border-border pl-3 text-muted-foreground">{text.slice(start, end)}</span>
        )}
      </span>
    );
    cursor = end;
  });
  parts.push(between(cursor));
  return <>{parts}</>;
}

/** "1 copy" / "3 copies": other files holding this same message. One opens directly; several open a list. */
function CopiesLink({ fileIds, matchedBy }: { fileIds: string[]; matchedBy: string }) {
  const label = `${fileIds.length} ${fileIds.length === 1 ? "copy" : "copies"}`;
  const explanation = `The same message in another file (for example the recipient's inbox and the sender's Sent folder), matched by ${matchedBy}.`;
  if (fileIds.length === 1) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <Link href={`/files/${fileIds[0]}`} className="text-primary hover:underline">
            {label}
          </Link>
        </TooltipTrigger>
        <TooltipContent className="max-w-64 text-xs leading-relaxed">{explanation}</TooltipContent>
      </Tooltip>
    );
  }
  return (
    <Popover>
      <PopoverTrigger className="text-primary hover:underline">{label}</PopoverTrigger>
      <PopoverContent align="start" className="w-64 space-y-2 p-3 text-xs">
        <p className="text-muted-foreground leading-relaxed">{explanation}</p>
        <ul className="space-y-1">
          {fileIds.map((fileId, index) => (
            <li key={fileId}>
              <Link href={`/files/${fileId}`} className="text-primary hover:underline">
                Copy {index + 1}
              </Link>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

const INVISIBLE_CHARS = /[\s\u200b-\u200d\u2060\ufeff\u00ad\u034f]/g;

/** How many web-hosted images an email is made of, when they are all it shows: no visible text of its own. */
function webImagesOnly(html: string | null | undefined): number {
  if (!html || typeof DOMParser === "undefined") return 0;
  const body = new DOMParser().parseFromString(html, "text/html").body;
  const webImages = [...body.querySelectorAll("img")].filter((img) => /^https?:/i.test(img.getAttribute("src") ?? ""));
  if (!webImages.length) return 0;
  body.querySelectorAll("style, script, [hidden]").forEach((el) => el.remove());
  body.querySelectorAll<HTMLElement>("[style]").forEach((el) => {
    if (/display:\s*none|visibility:\s*hidden|font-size:\s*0|max-height:\s*0/i.test(el.getAttribute("style") ?? ""))
      el.remove();
  });
  return (body.textContent ?? "").replace(INVISIBLE_CHARS, "") ? 0 : webImages.length;
}

/** Explains an email made of web pictures: they're shown as placeholders, never fetched. */
function WebImagesNotice({ html }: { html: string | null | undefined }) {
  const count = webImagesOnly(html);
  if (!count) return null;
  return (
    <p className="border-b border-border bg-muted/40 px-4 py-2 text-[11px] text-muted-foreground">
      This email is {count} picture{count === 1 ? "" : "s"} hosted on the web. They&apos;re never loaded here (that
      would tell the sender it was opened), so each shows as a dashed placeholder: hover one for its address. Any words
      hidden in the email (often filler added to get past spam filters) are under <b>Text</b>.
    </p>
  );
}
