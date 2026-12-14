"use client";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useCountries } from "@/features/locations/api";
import type { Country } from "@/features/locations/types";
import { cn } from "@/lib/utils";
import { Check, ChevronsUpDown, Globe, X } from "lucide-react";
import { useMemo, useState } from "react";

/** Countries matching `query` by alpha-2, alpha-3 or name; exact code matches first. */
function matchCountries(countries: Country[], query: string): Country[] {
  const q = query.trim().toLowerCase();
  if (!q) return countries;
  const isCode = (c: Country) => c.code.toLowerCase() === q || c.code3?.toLowerCase() === q;
  return countries
    .filter((c) => isCode(c) || c.name.toLowerCase().includes(q))
    .sort((a, b) => Number(isCode(b)) - Number(isCode(a)));
}

/** The name for a stored country code (the code itself when it isn't one the app knows). */
export function useCountryName() {
  const { data: countries = [] } = useCountries();
  const byCode = useMemo(() => new Map(countries.map((c) => [c.code, c.name])), [countries]);
  return (code: string | null | undefined) => (code ? (byCode.get(code) ?? code) : undefined);
}

type CountrySelectProps = {
  placeholder?: string;
  className?: string;
} & (
  | { multiple?: false; value?: string; onChange: (code: string | undefined) => void }
  | { multiple: true; value: string[]; onChange: (codes: string[]) => void }
);

/**
 * The app's one country picker. Type a two- or three-letter code or the name; it always shows the name and
 * stores the ISO alpha-2 code. `multiple` picks several (nationalities).
 */
export function CountrySelect(props: CountrySelectProps) {
  const { placeholder = "Any country", className } = props;
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const { data: countries = [], isPending } = useCountries();
  const name = useCountryName();
  const matches = useMemo(() => matchCountries(countries, query), [countries, query]);
  const picked = props.multiple ? props.value : props.value ? [props.value] : [];

  const choose = (code: string) => {
    if (props.multiple) {
      props.onChange(picked.includes(code) ? picked.filter((c) => c !== code) : [...picked, code]);
    } else {
      props.onChange(code === props.value ? undefined : code);
      setOpen(false);
    }
    setQuery("");
  };
  const clear = () => (props.multiple ? props.onChange([]) : props.onChange(undefined));

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          role="combobox"
          aria-expanded={open}
          className={cn(
            "h-9 w-full justify-between border-border bg-muted/40 px-3 text-xs font-normal hover:bg-muted/60",
            props.multiple && picked.length > 0 && "h-auto min-h-9 py-1",
            className
          )}
        >
          <span className="flex min-w-0 flex-wrap items-center gap-1">
            <Globe size={13} className="mr-1 shrink-0 text-muted-foreground" />
            {picked.length === 0 ? (
              <span className="text-muted-foreground">{placeholder}</span>
            ) : props.multiple ? (
              picked.map((code) => (
                <Badge key={code} variant="outline" className="h-5 border-border bg-muted px-1.5 text-[11px]">
                  {name(code)}
                </Badge>
              ))
            ) : (
              <span className="truncate text-foreground">{name(picked[0])}</span>
            )}
          </span>
          {picked.length > 0 ? (
            <span
              role="button"
              tabIndex={0}
              aria-label="Clear country"
              className="ml-2 shrink-0 text-muted-foreground hover:text-foreground"
              onClick={(event) => {
                event.stopPropagation();
                clear();
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.stopPropagation();
                  clear();
                }
              }}
            >
              <X size={12} />
            </span>
          ) : (
            <ChevronsUpDown className="ml-2 h-3 w-3 shrink-0 text-muted-foreground" />
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-72 border-border bg-popover p-0" align="start">
        <Command shouldFilter={false}>
          <CommandInput placeholder="Country, US or USA…" value={query} onValueChange={setQuery} className="text-xs" />
          <CommandList>
            {!isPending && matches.length === 0 && (
              <CommandEmpty className="py-4 text-xs text-muted-foreground">No country matches</CommandEmpty>
            )}
            <CommandGroup>
              {matches.map((country) => (
                <CommandItem
                  key={country.code}
                  value={country.code}
                  onSelect={() => choose(country.code)}
                  className="gap-2 text-xs"
                >
                  <Check
                    className={cn("h-3 w-3 shrink-0", picked.includes(country.code) ? "opacity-100" : "opacity-0")}
                  />
                  <span className="flex-1 truncate">{country.name}</span>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {country.code}
                    {country.code3 ? ` · ${country.code3}` : ""}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
