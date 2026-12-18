"use client";

import { EntityMentionText } from "@/features/entities/components/entity-mention-text";
import type { Mention } from "@/features/entities/types";
import { useFile, useTextCopies } from "@/features/files/api";
import { ChevronDown } from "lucide-react";
import { useMemo, useState } from "react";

interface FileGroup {
  /** The copy (copy-level mentions), or the text id for text spans -- shown through the oldest visible copy. */
  key: string;
  fileId?: string;
  textId?: string;
  datasetId?: string;
  count: number;
  firstOffset?: number;
}

function FileRow({ group }: { group: FileGroup }) {
  const [open, setOpen] = useState(false);
  const { data: copies } = useTextCopies(group.textId);
  const fileId = group.fileId ?? copies?.fileIds[0];
  const isUnknown = !fileId;
  const { data: file } = useFile(fileId);
  const label = file?.filename ?? (fileId ? `file ${fileId.slice(0, 8)}` : "unknown file");
  const datasetId = file?.datasetId ?? group.datasetId ?? "";

  return (
    <li className="overflow-hidden rounded-lg border border-border">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-xs hover:bg-muted/30"
      >
        <span className="min-w-0 truncate">
          <span className={file ? "font-medium text-foreground" : "font-mono text-muted-foreground"}>{label}</span>
          <span className="ml-2 text-muted-foreground">
            {group.count} mention{group.count > 1 ? "s" : ""}
          </span>
        </span>
        <ChevronDown
          size={14}
          className={`shrink-0 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open && !isUnknown && (
        <div className="max-h-96 overflow-auto border-t border-border bg-background">
          <EntityMentionText fileId={fileId} datasetId={datasetId} focusOffset={group.firstOffset} />
        </div>
      )}
    </li>
  );
}

/**
 * Presentational: a flat list of mentions grouped by the file they appear in,
 * each row expanding to the highlighted source text. Callers supply the mentions
 * (from an entity, a selector value, a file, ...).
 */
export function MentionsByFile({ mentions, emptyLabel }: { mentions: Mention[]; emptyLabel?: string }) {
  const byFile = useMemo(() => {
    const groups = new Map<string, FileGroup>();
    for (const m of mentions) {
      const textId = m.fileId ? undefined : m.mentionedType === "extractedText" ? m.mentionedId : undefined;
      const key = m.fileId ?? textId ?? "unknown";
      const g =
        groups.get(key) ??
        ({
          key,
          fileId: m.fileId ?? undefined,
          textId,
          datasetId: m.datasetIds[0],
          count: 0,
          firstOffset: m.startOffset ?? undefined,
        } as FileGroup);
      g.count += 1;
      if (g.firstOffset == null && m.startOffset != null) g.firstOffset = m.startOffset;
      groups.set(key, g);
    }
    return [...groups.values()];
  }, [mentions]);

  if (byFile.length === 0) {
    return <p className="text-[11px] italic text-muted-foreground">{emptyLabel ?? "No mentions recorded yet."}</p>;
  }

  return (
    <ul className="space-y-2">
      {byFile.map((g) => (
        <FileRow key={g.key} group={g} />
      ))}
    </ul>
  );
}
