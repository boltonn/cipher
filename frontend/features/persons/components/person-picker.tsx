"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useEntityList } from "@/features/entities/hooks/use-entities";
import { PersonAvatar } from "@/features/persons/components/person-avatar";
import { useCreatePerson, usePersonSearch } from "@/features/persons/hooks/use-persons";
import { useDebounce } from "@/hooks/use-debounce";
import { cn } from "@/lib/utils";
import { Check, ChevronsUpDown, PenLine, UserRound, UserRoundPlus } from "lucide-react";
import { useState } from "react";

interface PersonPickerProps {
  value?: string;
  valueName?: string;
  onSelect: (personId: string, personName?: string) => void;
  className?: string;
  /** Trigger text shown when nothing is picked. */
  placeholder?: string;
  /** Show a representative-face thumbnail beside each option (one fetch per row). */
  withAvatars?: boolean;
  /** Offer a "Create <query>" row when the search misses. */
  allowCreate?: boolean;
  /** Offer a "Use <query> as the name" row when the search misses (instead of creating a person). */
  onUseName?: (name: string) => void;
  /** A person never offered (the one whose page the picker is on). */
  excludeId?: string;
  /** Custom trigger element, replacing the default combobox button. */
  children?: React.ReactNode;
  align?: "start" | "center" | "end";
}

/** One option row: a person record, or a person entity found by name (auto-created ones included). */
interface PersonOption {
  id: string;
  name?: string | null;
  isVerified: boolean;
  isProvisional?: boolean;
  fileCount?: number;
}

export function PersonPicker({
  value,
  valueName,
  onSelect,
  className,
  placeholder = "Select a person…",
  withAvatars = false,
  allowCreate = true,
  onUseName,
  excludeId,
  children,
  align,
}: PersonPickerProps) {
  const [open, setOpen] = useState(false);
  const pick = (personId: string, personName?: string) => {
    onSelect(personId, personName);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {children ?? (
          <Button
            variant="outline"
            role="combobox"
            aria-expanded={open}
            className={cn("w-full justify-between bg-muted/40 border-border hover:bg-muted/60 text-xs h-10", className)}
          >
            <span className="flex items-center gap-2 truncate">
              <UserRound size={14} className="text-muted-foreground shrink-0" />
              {valueName ?? value ?? placeholder}
            </span>
            <ChevronsUpDown className="ml-2 h-3 w-3 shrink-0 text-muted-foreground" />
          </Button>
        )}
      </PopoverTrigger>
      <PopoverContent align={align} className={cn("p-0 bg-popover border-border", withAvatars ? "w-96" : "w-80")}>
        <PersonPickerList
          value={value}
          onSelect={pick}
          withAvatars={withAvatars}
          allowCreate={allowCreate}
          onUseName={
            onUseName &&
            ((name: string) => {
              onUseName(name);
              setOpen(false);
            })
          }
          excludeId={excludeId}
        />
      </PopoverContent>
    </Popover>
  );
}

/**
 * Search + results; mounted only while the popover is open, so a closed picker fetches nothing.
 * Empty query: the people list (verified, named, most faces first). Typed: every person entity by
 * name, auto-created ones included, ranked exact > prefix > contains > closest spelling.
 */
function PersonPickerList({
  value,
  onSelect,
  withAvatars,
  allowCreate,
  onUseName,
  excludeId,
}: Pick<PersonPickerProps, "value" | "onSelect" | "withAvatars" | "allowCreate" | "onUseName" | "excludeId">) {
  const [query, setQuery] = useState("");
  const debouncedQuery = useDebounce(query, 250).trim();

  const people = usePersonSearch({ limit: 20, page: 1 }, { enabled: !debouncedQuery });
  const named = useEntityList(
    { entityType: "person", query: debouncedQuery, sortBy: "relevance", limit: 20, page: 1 },
    !!debouncedQuery
  );
  const createPerson = useCreatePerson((personId) => onSelect(personId, query.trim()));

  const { data, isFetching } = debouncedQuery ? named : people;
  const options: PersonOption[] = (
    debouncedQuery
      ? (named.data?.data ?? []).map((e) => ({
          id: e.id,
          name: e.displayName,
          isVerified: e.isVerified,
          isProvisional: e.isProvisional,
          fileCount: e.fileCount,
        }))
      : (people.data?.data ?? [])
  ).filter((option) => option.id !== excludeId);
  const typed = query.trim();
  const exactMatch = options.some((p) => p.name?.toLowerCase() === typed.toLowerCase());
  const offerName = !!onUseName && !!typed;
  const offerCreate = allowCreate && !onUseName && !!typed && !exactMatch;

  return (
    <Command shouldFilter={false}>
      <CommandInput placeholder="Search people by name..." value={query} onValueChange={setQuery} className="text-xs" />
      <CommandList>
        {!isFetching && data && options.length === 0 && !offerName && !offerCreate && (
          <CommandEmpty className="text-xs text-muted-foreground py-4">
            {query ? "No people found" : `Type to search${allowCreate ? " or create a person" : ""}`}
          </CommandEmpty>
        )}
        <CommandGroup>
          {options.map((person) => (
            <CommandItem
              key={person.id}
              value={person.id}
              onSelect={() => onSelect(person.id, person.name ?? undefined)}
              className="text-xs gap-2"
            >
              {withAvatars ? (
                <PersonAvatar
                  person={{ id: person.id, name: person.name ?? undefined }}
                  size="sm"
                  className="shrink-0"
                />
              ) : (
                <Check className={cn("h-3 w-3", value === person.id ? "opacity-100" : "opacity-0")} />
              )}
              <span className="truncate flex-1">{person.name || "Unnamed"}</span>
              {person.fileCount != null && person.fileCount > 0 && (
                <span className="shrink-0 text-[11px] text-muted-foreground tabular-nums">
                  {person.fileCount.toLocaleString()} file{person.fileCount === 1 ? "" : "s"}
                </span>
              )}
              {person.isVerified ? (
                <Badge className="bg-primary/10 text-primary border-none text-[11px] px-1 py-0">Verified</Badge>
              ) : (
                person.isProvisional && (
                  <Badge className="bg-annotation/10 text-annotation border-none text-[11px] px-1 py-0">
                    Auto-created
                  </Badge>
                )
              )}
              {withAvatars && value === person.id && <Check className="h-3 w-3 shrink-0 text-primary" />}
            </CommandItem>
          ))}
        </CommandGroup>
        {offerName && (
          <CommandGroup>
            <CommandItem value={`name-${typed}`} onSelect={() => onUseName(typed)} className="text-xs gap-2">
              <PenLine className="h-3 w-3" />
              Use &quot;{typed}&quot; as the name
            </CommandItem>
          </CommandGroup>
        )}
        {offerCreate && (
          <CommandGroup>
            <CommandItem
              value={`create-${query}`}
              onSelect={() => createPerson.mutate({ name: typed })}
              disabled={createPerson.isPending}
              className="text-xs gap-2 text-annotation"
            >
              <UserRoundPlus className="h-3 w-3" />
              Create &quot;{typed}&quot;
            </CommandItem>
          </CommandGroup>
        )}
      </CommandList>
    </Command>
  );
}
