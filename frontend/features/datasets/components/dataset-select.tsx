"use client";

import {
  DatasetMultiSelectCombobox,
  type DiscoverableCheck,
} from "@/features/datasets/components/dataset-multi-select-combobox";
import { cn } from "@/lib/utils";

interface DatasetSelectProps {
  datasetIds: string[];
  onChange: (datasetIds: string[]) => void;
  /** Trigger text when nothing is selected. */
  placeholder?: string;
  className?: string;
  /** The "All discoverable datasets" option (pages that can check them). */
  discoverableCheck?: DiscoverableCheck;
}

/** The page-header dataset picker: several datasets at once, names on the trigger. */
export function DatasetSelect({
  datasetIds,
  onChange,
  placeholder = "Select datasets",
  className,
  discoverableCheck,
}: DatasetSelectProps) {
  return (
    <DatasetMultiSelectCombobox
      compact
      value={datasetIds}
      onChange={onChange}
      discoverableCheck={discoverableCheck}
      placeholder={placeholder}
      className="w-52"
      triggerClassName={cn("h-9", className)}
    />
  );
}
