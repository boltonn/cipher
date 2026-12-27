"use client";

import {
  FilterPill,
  FilterTree,
  treeSummary,
  type FilterTreeNode,
  type FilterTreeSelection,
} from "@/components/filter-group";
import { Button } from "@/components/ui/button";
import { InfoHint } from "@/components/ui/info-hint";
import { Input } from "@/components/ui/input";
import { NumberStepper } from "@/components/ui/number-stepper";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import {
  listOf,
  paramsFor,
  type AnalyticParamDef,
  type FiletypeSelection,
  type ParamValues,
} from "@/features/datasets/request-types";
import type { FiletypeBreakdownItem } from "@/features/datasets/types";
import { filetypeTree } from "@/features/files/lib/filetype-tree";
import { cn, humanize } from "@/lib/utils";
import { RotateCcw } from "lucide-react";

const FILETYPE_KEYS = ["filetypeGroups", "filetypes", "excludeFiletypes"] as const;
const FIRST_LIMIT = 10;
const FIRST_SHARE = 0.5;

/** The options with some changed; whatever is back at its default is left out. */
function changed(params: AnalyticParamDef[], values: ParamValues, changes: ParamValues): ParamValues {
  const defaults = new Map(params.map((param) => [param.key, param.defaultValue]));
  return Object.fromEntries(
    Object.entries({ ...values, ...changes }).filter(
      ([key, value]) => value !== undefined && String(value) !== String(defaults.get(key) ?? "")
    )
  );
}

/** Which of the dataset's files to read, as the app's Type filter: whole groups, or single filetypes in them. */
function FiletypeSetting({
  param,
  values,
  filetypes,
  onChange,
}: {
  param: AnalyticParamDef;
  values: ParamValues;
  filetypes: FiletypeBreakdownItem[];
  onChange: (changes: ParamValues) => void;
}) {
  const defaults = listOf(param.defaultValue);
  const groups = listOf(values.filetypeGroups ?? param.defaultValue);
  const single = new Set(listOf(values.filetypes));
  const excluded = new Set(listOf(values.excludeFiletypes));
  const nodes = filetypeTree(
    filetypes.flatMap(({ filetype, filetypeGroup, count }) =>
      filetypeGroup && param.options?.includes(filetypeGroup) ? [{ filetype, filetypeGroup, fileCount: count }] : []
    )
  );
  const childrenOf = (node: FilterTreeNode) => node.children?.map((child) => child.value) ?? [];
  const isCut = (node: FilterTreeNode) => childrenOf(node).some((filetype) => excluded.has(filetype));
  const selection: FilterTreeSelection = {
    groups: nodes.filter((node) => groups.includes(node.value) && !isCut(node)).map((node) => node.value),
    items: nodes.flatMap((node) =>
      childrenOf(node).filter((filetype) =>
        groups.includes(node.value) ? isCut(node) && !excluded.has(filetype) : single.has(filetype)
      )
    ),
  };
  const isChanged = FILETYPE_KEYS.some((key) => values[key] !== undefined);

  const choose = ({ groups: whole, items }: FilterTreeSelection) => {
    if (!whole.length && !items.length) return;
    const present = new Set(nodes.map((node) => node.value));
    const next = {
      filetypeGroups: groups.filter((group) => !present.has(group)),
      filetypes: [] as string[],
      excludeFiletypes: [] as string[],
    };
    for (const node of nodes) {
      const ticked = childrenOf(node).filter((filetype) => items.includes(filetype));
      const isDefault = defaults.includes(node.value);
      if (whole.includes(node.value) || (ticked.length && isDefault)) next.filetypeGroups.push(node.value);
      if (!ticked.length) continue;
      if (isDefault) next.excludeFiletypes.push(...childrenOf(node).filter((filetype) => !ticked.includes(filetype)));
      else next.filetypes.push(...ticked);
    }
    const isDefaultGroups =
      next.filetypeGroups.length === defaults.length && defaults.every((group) => next.filetypeGroups.includes(group));
    onChange({
      filetypeGroups: isDefaultGroups ? undefined : next.filetypeGroups,
      filetypes: next.filetypes.length ? next.filetypes : undefined,
      excludeFiletypes: next.excludeFiletypes.length ? next.excludeFiletypes : undefined,
    });
  };

  return (
    <FilterPill
      menu
      label="File types"
      summary={treeSummary(nodes, selection) ?? "None in this folder"}
      active={isChanged}
      onClear={() => onChange(Object.fromEntries(FILETYPE_KEYS.map((key) => [key, undefined])))}
    >
      <FilterTree nodes={nodes} selection={selection} onChange={choose} footer={false} />
    </FilterPill>
  );
}

/** Whether an analytic reads this kind of file. */
export const isRead = (reads: FiletypeSelection | undefined, { filetype, filetypeGroup }: FiletypeBreakdownItem) =>
  !!reads?.filetypes.includes(filetype) || (!!filetypeGroup && !!reads?.filetypeGroups.includes(filetypeGroup));

/** The dataset's files an analytic can be limited to, for one that reads only certain files; none without a choice. */
export function filesToChoose(type: string, reads: FiletypeSelection | undefined, filetypes: FiletypeBreakdownItem[]) {
  const keys = paramsFor(type).map((param) => param.key);
  if (!keys.includes("filetypes") || keys.includes("filetypeGroups")) return [];
  const readable = filetypes.filter((item) => isRead(reads, item));
  return readable.length > 1 ? readable : [];
}

/** For an analytic that reads only certain files: which of those. */
function ReadableFiletypeSetting({
  values,
  filetypes,
  onChange,
}: {
  values: ParamValues;
  /** The ones it can read here. */
  filetypes: FiletypeBreakdownItem[];
  onChange: (changes: ParamValues) => void;
}) {
  const nodes = filetypeTree(
    filetypes.flatMap(({ filetype, filetypeGroup, count }) =>
      filetypeGroup ? [{ filetype, filetypeGroup, fileCount: count }] : []
    )
    // "Documents" would say more than it reads: those stand on their own.
  ).flatMap((node) => (node.value === "document" ? (node.children ?? []) : [node]));
  const typesOf = (node: FilterTreeNode) => node.children?.map((child) => child.value) ?? [node.value];
  const only = listOf(values.filetypes);
  const isChosen = (filetype: string) => !only.length || only.includes(filetype);
  const whole = nodes.filter((node) => typesOf(node).every(isChosen));
  const selection: FilterTreeSelection = {
    groups: whole.map((node) => node.value),
    items: nodes.filter((node) => !whole.includes(node)).flatMap((node) => typesOf(node).filter(isChosen)),
  };
  const choose = ({ groups, items }: FilterTreeSelection) => {
    const chosen = nodes.flatMap((node) =>
      typesOf(node).filter((filetype) => groups.includes(node.value) || items.includes(filetype))
    );
    if (chosen.length) onChange({ filetypes: chosen.length === filetypes.length ? undefined : chosen });
  };
  return (
    <FilterPill
      menu
      label="File types"
      summary={treeSummary(nodes, selection)}
      active={only.length > 0}
      onClear={() => onChange({ filetypes: undefined })}
    >
      <FilterTree nodes={nodes} selection={selection} onChange={choose} footer={false} />
    </FilterPill>
  );
}

function ParamControl({
  param,
  value,
  isDisabled,
  onChange,
}: {
  param: AnalyticParamDef;
  value: unknown;
  isDisabled: boolean;
  onChange: (value: unknown) => void;
}) {
  if (param.kind === "boolean") {
    return (
      <Switch
        size="sm"
        aria-label={param.label}
        checked={value === true}
        onCheckedChange={onChange}
        disabled={isDisabled}
      />
    );
  }
  if (param.kind === "select") {
    return (
      <Select value={String(value)} onValueChange={onChange} disabled={isDisabled}>
        <SelectTrigger size="sm" aria-label={param.label} className="h-7 max-w-48 text-xs">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {param.options?.map((option) => (
            <SelectItem key={option} value={option} className="text-xs">
              {param.optionLabels?.[option] ?? humanize(option)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  }
  if (param.kind === "number") {
    const isShare = param.max === 1;
    if (value === "") {
      return (
        <Button
          variant="outline"
          size="sm"
          className="h-7 px-2 text-xs font-normal"
          onClick={() => onChange(isShare ? FIRST_SHARE : FIRST_LIMIT)}
          disabled={isDisabled}
        >
          {param.emptyLabel ?? "Default"}
        </Button>
      );
    }
    const scale = isShare ? 100 : 1;
    return (
      <NumberStepper
        label={param.label}
        value={Math.round(Number(value) * scale)}
        min={(param.min ?? 0) * scale}
        max={param.max === undefined ? undefined : param.max * scale}
        step={isShare ? 5 : Number(param.defaultValue) >= 64 ? 32 : (param.step ?? 1)}
        unit={isShare ? "%" : undefined}
        onCommit={(next) => onChange(next / scale)}
        disabled={isDisabled}
      />
    );
  }
  return (
    <Input
      key={String(value)}
      aria-label={param.label}
      defaultValue={String(value)}
      placeholder={param.placeholder}
      disabled={isDisabled}
      onBlur={(event) => onChange(event.target.value.trim() || undefined)}
      onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
      className="h-7 w-32 text-xs"
    />
  );
}

/** One option: its name and what it does, the control, and once changed a way back. */
function Setting({
  label,
  info,
  isDisabled = false,
  onReset,
  children,
}: {
  label: string;
  info?: string;
  isDisabled?: boolean;
  /** Missing while it is as it was. */
  onReset?: () => void;
  children: React.ReactNode;
}) {
  return (
    <li className="flex min-h-7 items-center gap-2">
      <span className={cn("text-xs text-foreground", isDisabled && "text-muted-foreground/60")}>{label}</span>
      {info && <InfoHint text={info} />}
      <span className="ml-auto flex shrink-0 items-center gap-1.5">
        {onReset && (
          <button
            type="button"
            aria-label={`Reset ${label}`}
            title="Back to the default"
            onClick={onReset}
            className="text-muted-foreground hover:text-foreground"
          >
            <RotateCcw className="size-3" />
          </button>
        )}
        {children}
      </span>
    </li>
  );
}

const FIRST_GUESS = 0.05;

/**
 * The options worth changing on one analytic: which files it reads, and how sure or how thorough to be. With `onGuess`,
 * also the share of its files the user expects it to read, for a time estimate before those can be counted.
 */
export function AnalyticSettings({
  type,
  values,
  filetypes,
  readable,
  onChange,
  guess,
  onGuess,
}: {
  type: string;
  values: ParamValues;
  /** The dataset's files, for the file types to choose from. */
  filetypes: FiletypeBreakdownItem[];
  /** From `filesToChoose`: which of the files it can read. */
  readable: FiletypeBreakdownItem[];
  onChange: (values: ParamValues) => void;
  guess?: number;
  onGuess?: (guess: number | undefined) => void;
}) {
  const params = paramsFor(type);
  const shown = params.filter((param) => !param.isTuning && param.kind !== "filetypes");
  const change = (changes: ParamValues) => onChange(changed(params, values, changes));

  return (
    <ul className="space-y-2.5">
      {onGuess && (
        <Setting
          label="My guess, for the time only"
          info="It reads only the files that look like one, and those can't be counted until the analytic above it has run. For a time now, guess their share. This changes nothing but the estimate."
          onReset={guess === undefined ? undefined : () => onGuess(undefined)}
        >
          {guess === undefined ? (
            <Button
              variant="outline"
              size="sm"
              className="h-7 px-2 text-xs font-normal"
              onClick={() => onGuess(FIRST_GUESS)}
            >
              No guess
            </Button>
          ) : (
            <NumberStepper
              label="My guess"
              value={Math.round(guess * 100)}
              min={1}
              max={100}
              unit="%"
              onCommit={(next) => onGuess(next / 100)}
            />
          )}
        </Setting>
      )}
      {readable.length > 0 && (
        <li className="flex">
          <ReadableFiletypeSetting values={values} filetypes={readable} onChange={change} />
        </li>
      )}
      {shown.map((param) => {
        const value = values[param.key] ?? param.defaultValue;
        const isDisabled = !!param.onlyWith && !values[param.onlyWith];
        if (param.key === "filetypeGroups") {
          return (
            <li key={param.key} className="flex">
              <FiletypeSetting param={param} values={values} filetypes={filetypes} onChange={change} />
            </li>
          );
        }
        return (
          <Setting
            key={param.key}
            label={param.label}
            info={param.info}
            isDisabled={isDisabled}
            onReset={values[param.key] === undefined ? undefined : () => change({ [param.key]: undefined })}
          >
            <ParamControl
              param={param}
              value={value}
              isDisabled={isDisabled}
              onChange={(next) => change({ [param.key]: next })}
            />
          </Setting>
        );
      })}
    </ul>
  );
}
