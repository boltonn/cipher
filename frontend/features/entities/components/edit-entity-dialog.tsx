"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { CountrySelect } from "@/features/locations/components/country-select";
import { ProvenanceTagsInput } from "@/features/tags/components/provenance-tags-input";
import { EntityPicker } from "@/features/entities/components/entity-picker";
import {
  useOrganizationStructure,
  useUpdateEntity,
  useUpdateEntityDetail,
} from "@/features/entities/hooks/use-entities";
import { useAddSubUnits, useRemoveParent } from "@/features/organizations/hooks/use-organization";
import type { Entity, EntityDetail } from "@/features/entities/types";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { entityLabel } from "@/features/entities/lib/entity-label";

interface EditEntityDialogProps {
  entity: Entity;
  detail?: EntityDetail | null;
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
}

const pick = (d: EntityDetail | null | undefined, key: keyof EntityDetail) => {
  const v = d?.[key];
  return v != null && v !== "" ? String(v) : "";
};

export function EditEntityDialog({ entity, detail, isOpen, onOpenChange }: EditEntityDialogProps) {
  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto border-border bg-card sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit {entity.entityType}</DialogTitle>
        </DialogHeader>
        <EditEntityForm key={String(isOpen)} entity={entity} detail={detail} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function EditEntityForm({
  entity,
  detail,
  onDone,
}: {
  entity: Entity;
  detail?: EntityDetail | null;
  onDone: () => void;
}) {
  const [displayName, setDisplayName] = useState(entity.displayName ?? "");
  const [tags, setTags] = useState<string[]>(entity.tags ?? []);
  const [notes, setNotes] = useState(entity.notes ?? "");
  const [isVerified, setIsVerified] = useState(entity.isVerified);

  // detail fields (org / location / selector)
  // The parent is the organization's one `sub_org_of` edge; undefined = unchanged.
  const { data: structure } = useOrganizationStructure(entity.entityType === "organization" ? entity.id : undefined);
  const currentParent = structure?.ancestors[0];
  const [parentChoice, setParentChoice] = useState<{ id: string; name?: string } | null | undefined>(undefined);
  const parent =
    parentChoice === undefined
      ? currentParent
        ? { id: currentParent.id, name: entityLabel(currentParent.displayName) }
        : null
      : parentChoice;
  const addSubUnits = useAddSubUnits();
  const removeParent = useRemoveParent();
  const [country, setCountry] = useState(pick(detail, "country"));
  const [address, setAddress] = useState(pick(detail, "address"));
  const [latitude, setLatitude] = useState(pick(detail, "latitude"));
  const [longitude, setLongitude] = useState(pick(detail, "longitude"));
  const [adminArea, setAdminArea] = useState(pick(detail, "adminArea"));
  const [rawValue, setRawValue] = useState(pick(detail, "rawValue"));
  const [regionHint, setRegionHint] = useState(pick(detail, "regionHint"));
  const [vehicle, setVehicle] = useState(() => ({
    make: pick(detail, "make"),
    model: pick(detail, "model"),
    year: pick(detail, "year"),
    color: pick(detail, "color"),
    bodyType: pick(detail, "bodyType"),
    vin: pick(detail, "vin"),
  }));

  const updateEntity = useUpdateEntity(entity.id);
  const updateDetail = useUpdateEntityDetail(entity.id);
  const pending = updateEntity.isPending || updateDetail.isPending || addSubUnits.isPending || removeParent.isPending;

  const handleSubmit = async () => {
    await updateEntity.mutateAsync({
      displayName: displayName.trim() || entity.displayName || undefined,
      tags,
      notes: notes.trim() || undefined,
      isVerified,
    });

    if (entity.entityType === "organization") {
      await updateDetail.mutateAsync({ country: country || null });
      if (parentChoice !== undefined && parentChoice?.id !== currentParent?.id) {
        if (parentChoice) {
          const { skipped } = await addSubUnits.mutateAsync({ parentId: parentChoice.id, unitIds: [entity.id] });
          if (skipped.length) toast.warning(skipped[0].reason);
        } else {
          await removeParent.mutateAsync(entity.id);
        }
      }
    } else if (entity.entityType === "location") {
      await updateDetail.mutateAsync({
        address: address || null,
        latitude: latitude ? Number(latitude) : null,
        longitude: longitude ? Number(longitude) : null,
        country: country || null,
        adminArea: adminArea || null,
      });
    } else if (entity.entityType === "selector") {
      await updateDetail.mutateAsync({
        rawValue: rawValue || null,
        regionHint: regionHint || null,
      });
    } else if (entity.entityType === "vehicle") {
      await updateDetail.mutateAsync({
        make: vehicle.make || null,
        model: vehicle.model || null,
        year: vehicle.year ? Number(vehicle.year) : null,
        color: vehicle.color || null,
        bodyType: vehicle.bodyType || null,
        vin: vehicle.vin.trim().toUpperCase() || null,
      });
    }
    onDone();
  };

  return (
    <>
      <div className="space-y-4">
        <FieldRow label="Display name">
          <Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} className="bg-muted/40 text-sm" />
        </FieldRow>

        <FieldRow label="Tags">
          <ProvenanceTagsInput target={{ targetType: "entity", targetId: entity.id }} value={tags} onChange={setTags} />
        </FieldRow>

        <FieldRow label="Notes">
          <Textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Analyst notes…"
            className="min-h-20 bg-muted/40 text-sm"
          />
        </FieldRow>

        {entity.entityType === "person" && !entity.isProvisional && (
          <p className="rounded-md border border-border/60 bg-muted/30 p-3 text-[11px] text-muted-foreground">
            Person attributes (date of birth, sex, nationality) are edited in{" "}
            <Link href={`/persons/${entity.id}`} className="font-semibold text-primary hover:underline">
              Persons
            </Link>
            .
          </p>
        )}

        {entity.entityType === "person" && entity.isProvisional && (
          <p className="rounded-md border border-border/60 bg-muted/30 p-3 text-[11px] text-muted-foreground">
            Auto-created person — made by the resolver from a name, not yet verified as a Persons record. Verify it or
            merge it into a real person on the Entities page’s Verify tab.
          </p>
        )}

        {entity.entityType === "organization" && (
          <>
            <FieldRow label="Country">
              <CountrySelect
                value={country || undefined}
                onChange={(code) => setCountry(code ?? "")}
                placeholder="No country"
                className="h-10 text-sm"
              />
            </FieldRow>
            <FieldRow label="Parent organization">
              <div className="flex items-center gap-2">
                <EntityPicker
                  value={parent?.id}
                  valueName={parent?.name}
                  entityTypes={["organization"]}
                  placeholder="None — top-level organization"
                  onSelect={(id, name) => id !== entity.id && setParentChoice({ id, name })}
                  className="min-w-0 flex-1"
                />
                {parent && (
                  <Button variant="ghost" size="sm" className="h-8 px-2 text-xs" onClick={() => setParentChoice(null)}>
                    Clear
                  </Button>
                )}
              </div>
            </FieldRow>
          </>
        )}

        {entity.entityType === "location" && (
          <>
            <FieldRow label="Address">
              <Input value={address} onChange={(e) => setAddress(e.target.value)} className="bg-muted/40 text-sm" />
            </FieldRow>
            <div className="grid grid-cols-2 gap-3">
              <FieldRow label="Latitude">
                <Input value={latitude} onChange={(e) => setLatitude(e.target.value)} className="bg-muted/40 text-sm" />
              </FieldRow>
              <FieldRow label="Longitude">
                <Input
                  value={longitude}
                  onChange={(e) => setLongitude(e.target.value)}
                  className="bg-muted/40 text-sm"
                />
              </FieldRow>
              <FieldRow label="Country">
                <CountrySelect
                  value={country || undefined}
                  onChange={(code) => setCountry(code ?? "")}
                  placeholder="No country"
                  className="h-10 text-sm"
                />
              </FieldRow>
              <FieldRow label="Admin area">
                <Input
                  value={adminArea}
                  onChange={(e) => setAdminArea(e.target.value)}
                  className="bg-muted/40 text-sm"
                />
              </FieldRow>
            </div>
          </>
        )}

        {entity.entityType === "selector" && (
          <div className="grid grid-cols-2 gap-3">
            <FieldRow label="Raw value">
              <Input value={rawValue} onChange={(e) => setRawValue(e.target.value)} className="bg-muted/40 text-sm" />
            </FieldRow>
            <FieldRow label="Region hint">
              <Input
                value={regionHint}
                onChange={(e) => setRegionHint(e.target.value)}
                className="bg-muted/40 text-sm"
              />
            </FieldRow>
          </div>
        )}

        {entity.entityType === "vehicle" && (
          <div className="grid grid-cols-2 gap-3">
            {(
              [
                ["make", "Make"],
                ["model", "Model"],
                ["year", "Year"],
                ["color", "Colour"],
                ["bodyType", "Body type"],
                ["vin", "VIN"],
              ] as const
            ).map(([key, label]) => (
              <FieldRow key={key} label={label}>
                <Input
                  value={vehicle[key]}
                  inputMode={key === "year" ? "numeric" : undefined}
                  maxLength={key === "vin" ? 17 : undefined}
                  onChange={(e) => setVehicle((v) => ({ ...v, [key]: e.target.value }))}
                  className="bg-muted/40 text-sm"
                />
              </FieldRow>
            ))}
          </div>
        )}

        <div className="flex items-center justify-between">
          <Label htmlFor="edit-entity-verified" className="text-[12px] font-medium text-muted-foreground">
            Verified entity
          </Label>
          <Switch id="edit-entity-verified" checked={isVerified} onCheckedChange={setIsVerified} />
        </div>

        {(updateEntity.isError || updateDetail.isError) && (
          <Alert variant="destructive">
            <AlertDescription>Failed to save changes.</AlertDescription>
          </Alert>
        )}
      </div>

      <DialogFooter>
        <Button variant="ghost" onClick={onDone} className="text-muted-foreground">
          Cancel
        </Button>
        <Button onClick={handleSubmit} disabled={pending} className="gap-2 bg-primary hover:bg-primary">
          {pending && <Loader2 size={14} className="animate-spin" />}
          Save changes
        </Button>
      </DialogFooter>
    </>
  );
}

function FieldRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <Field>
      <FieldLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</FieldLabel>
      {children}
    </Field>
  );
}
