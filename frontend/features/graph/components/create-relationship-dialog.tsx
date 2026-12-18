"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { entitiesService } from "@/features/entities/api";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import { ENTITY_TYPE_META } from "@/features/entities/components/entity-type-meta";
import { useEntity, useOntology } from "@/features/entities/hooks/use-entities";
import type { EntityType, OntologyRelationship, RelationshipType } from "@/features/entities/types";
import { edgeRole, ontologyHref, plainDescription } from "@/features/entities/lib/ontology-text";
import { KNOWLEDGE_MUTATION } from "@/lib/query-invalidation";
import { cn, humanize } from "@/lib/utils";
import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { isAxiosError } from "axios";
import { ArrowDownUp, Loader2, Spline } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { entityLabel } from "@/features/entities/lib/entity-label";

export interface RelationshipEnds {
  srcId?: string;
  dstId?: string;
}

/** Relationship types the ontology allows from `src` to `dst` (or the other way round). */
function allowedTypes(
  relationships: OntologyRelationship[],
  src: EntityType,
  dst: EntityType
): { spec: OntologyRelationship; reversed: boolean }[] {
  return relationships
    .filter((spec) => !spec.isLowSignal)
    .flatMap((spec): { spec: OntologyRelationship; reversed: boolean }[] => {
      if (spec.allowedSrc.includes(src) && spec.allowedDst.includes(dst)) return [{ spec, reversed: false }];
      if (spec.allowedSrc.includes(dst) && spec.allowedDst.includes(src)) return [{ spec, reversed: true }];
      return [];
    });
}

/** Create a relationship between two entities, offering only the types the ontology allows between them. */
export function CreateRelationshipDialog({
  ends,
  datasetIds,
  onClose,
}: {
  /** null = closed */
  ends: RelationshipEnds | null;
  datasetIds: string[];
  onClose: () => void;
}) {
  return (
    <Dialog open={!!ends} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        {ends && (
          <CreateRelationshipForm
            key={`${ends.srcId}|${ends.dstId}`}
            initial={ends}
            datasetIds={datasetIds}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function CreateRelationshipForm({
  initial,
  datasetIds,
  onClose,
}: {
  initial: RelationshipEnds;
  datasetIds: string[];
  onClose: () => void;
}) {
  const [srcId, setSrcId] = useState(initial.srcId);
  const [dstId, setDstId] = useState(initial.dstId);
  const [chosen, setChosen] = useState<RelationshipType | null>(null);
  const [role, setRole] = useState<string | null>(null);
  const { data: src } = useEntity(srcId);
  const { data: dst } = useEntity(dstId);
  const { data: ontology } = useOntology();
  const options = src && dst && ontology ? allowedTypes(ontology.relationships, src.entityType, dst.entityType) : [];
  const picked = options.find((o) => o.spec.relationshipType === chosen);
  const roleSpec = picked && edgeRole(picked.spec, (picked.reversed ? src : dst)?.entityType);

  const create = useMutation({
    meta: KNOWLEDGE_MUTATION,
    mutationFn: () => {
      if (!picked || !srcId || !dstId) throw new Error("Pick both ends and a relationship");
      const [from, to] = picked.reversed ? [dstId, srcId] : [srcId, dstId];
      return entitiesService.createRelationship(from, {
        dstEntityId: to,
        relationshipType: picked.spec.relationshipType,
        attributes: role?.trim() ? { role: role.trim() } : undefined,
      });
    },
    onSuccess: () => {
      toast.success("Relationship added");
      onClose();
    },
  });
  const swap = () => {
    setSrcId(dstId);
    setDstId(srcId);
  };
  const end = (
    label: string,
    id: string | undefined,
    name: string | undefined,
    type: EntityType | undefined,
    onPick: (id: string) => void
  ) => (
    <Field>
      <FieldLabel className="flex items-center gap-1.5">
        {label}
        {type && (
          <span className={cn("text-[11px] font-normal", ENTITY_TYPE_META[type].textClass)}>
            {ENTITY_TYPE_META[type].label.toLowerCase()}
          </span>
        )}
      </FieldLabel>
      <EntityPicker
        value={id}
        valueName={name}
        datasetIds={datasetIds}
        onSelect={(picked) => {
          onPick(picked);
          setChosen(null);
        }}
        placeholder="Search for an entity…"
        className="h-9"
      />
    </Field>
  );

  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex items-center gap-2">
          <Spline size={16} /> Add relationship
        </DialogTitle>
        <DialogDescription>
          Only the relationships the{" "}
          <Link href={ontologyHref()} target="_blank" className="text-primary hover:underline">
            ontology
          </Link>{" "}
          allows between these two kinds of entity are offered. It is saved as yours (manual).
        </DialogDescription>
      </DialogHeader>
      <div className="space-y-3">
        {end("From", srcId, src && entityLabel(src.displayName), src?.entityType, setSrcId)}
        <div className="flex justify-center">
          <Button variant="ghost" size="sm" onClick={swap} className="h-7 gap-1.5 text-xs">
            <ArrowDownUp size={12} /> Swap
          </Button>
        </div>
        {end("To", dstId, dst && entityLabel(dst.displayName), dst?.entityType, setDstId)}

        {src && dst && (
          <Field>
            <FieldLabel>Relationship</FieldLabel>
            {options.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                No relationship is allowed between a {ENTITY_TYPE_META[src.entityType].label.toLowerCase()} and a{" "}
                {ENTITY_TYPE_META[dst.entityType].label.toLowerCase()}.
              </p>
            ) : (
              <div className="max-h-64 space-y-1 overflow-y-auto">
                {options.map(({ spec, reversed }) => (
                  <button
                    key={spec.relationshipType}
                    type="button"
                    onClick={() => {
                      setChosen(spec.relationshipType);
                      setRole(null);
                    }}
                    aria-pressed={chosen === spec.relationshipType}
                    className={cn(
                      "flex w-full flex-col rounded-md border px-2.5 py-1.5 text-left",
                      chosen === spec.relationshipType
                        ? "border-primary/50 bg-primary/10"
                        : "border-border hover:bg-muted"
                    )}
                  >
                    <span className="text-xs font-medium text-foreground">
                      {reversed
                        ? `${dst.displayName} ${spec.label.toLowerCase()} ${src.displayName}`
                        : `${src.displayName} ${spec.label.toLowerCase()} ${dst.displayName}`}
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {plainDescription(spec.description)}
                      {spec.examples[0] &&
                        ` For example, ${spec.examples[0].src} ${spec.label.toLowerCase()} ${spec.examples[0].dst}.`}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </Field>
        )}
        {picked && roleSpec && (
          <Field>
            <FieldLabel>
              {roleSpec.label} of {picked.reversed ? dst?.displayName : src?.displayName}
            </FieldLabel>
            {roleSpec.values.length === 0 ? (
              <Input
                value={role ?? ""}
                onChange={(e) => setRole(e.target.value)}
                placeholder="Optional, e.g. General Manager"
                className="h-9 text-xs"
              />
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {roleSpec.values.map((r) => (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setRole(role === r ? null : r)}
                    aria-pressed={role === r}
                    className={cn(
                      "rounded-md border px-2 py-1 text-xs",
                      role === r
                        ? "border-primary/50 bg-primary/10 text-foreground"
                        : "border-border text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {humanize(r)}
                  </button>
                ))}
              </div>
            )}
          </Field>
        )}
        {create.isError && (
          <Alert variant="destructive">
            <AlertDescription>
              {isAxiosError(create.error)
                ? String(create.error.response?.data?.detail ?? create.error.message)
                : create.error.message}
            </AlertDescription>
          </Alert>
        )}
      </div>
      <DialogFooter>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button onClick={() => create.mutate()} disabled={!picked || create.isPending} className="gap-1.5">
          {create.isPending && <Loader2 size={14} className="animate-spin" />}
          Add relationship
        </Button>
      </DialogFooter>
    </>
  );
}
