"use client";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useUpdateEntity } from "@/features/entities/hooks/use-entities";
import { useUpdatePerson } from "@/features/persons/hooks/use-persons";
import { cn } from "@/lib/utils";
import { Tag } from "lucide-react";
import { ProvenanceTagsInput } from "./provenance-tags-input";
import { TagChips } from "./tag-chips";

/**
 * An entity's tags on its page, editable in place: chips, then a Tag button opening the shared tag input
 * (vocabulary, New tag dialog). A person's tags live on its entity (same id) but save through the person.
 */
export function EntityTags({
  entityId,
  tags,
  isPerson = false,
  className,
}: {
  entityId: string;
  tags: string[];
  isPerson?: boolean;
  className?: string;
}) {
  const updateEntity = useUpdateEntity(entityId);
  const updatePerson = useUpdatePerson(entityId);
  const save = (next: string[]) => (isPerson ? updatePerson : updateEntity).mutateAsync({ tags: next });

  return (
    <div className={cn("flex flex-wrap items-center gap-2", className)}>
      <TagChips tags={tags} targetType="entity" size="md" className="contents" />
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="outline" size="sm" className="h-7 gap-1.5 px-2.5 text-xs text-muted-foreground">
            <Tag className="size-3.5" />
            {tags.length ? "Edit tags" : "Add tags"}
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-72 p-3" align="start">
          <ProvenanceTagsInput
            target={{ targetType: "entity", targetId: entityId }}
            value={tags}
            onChange={save}
            placeholder="Add a tag..."
          />
        </PopoverContent>
      </Popover>
    </div>
  );
}
