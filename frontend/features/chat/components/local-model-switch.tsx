"use client";

import { Switch } from "@/components/ui/switch";
import { useLocalModel, useSwitchLocalModel, type LocalModelStatus } from "@/features/chat/api";
import { useIsAdmin } from "@/features/users/hooks/use-me";

const LABELS: Record<LocalModelStatus["state"], string> = {
  on: "On",
  starting: "Starting…",
  off: "Off",
  processing: "Off while processing",
};

/** Turns the local model on or off where it shares its GPU with processing; nothing elsewhere. */
export function LocalModelSwitch() {
  const { data: localModel } = useLocalModel();
  const switchModel = useSwitchLocalModel();
  const isAdmin = useIsAdmin();
  if (!localModel?.isSwitchable) return null;
  const { state } = localModel;
  return (
    <label className="flex items-center gap-2 text-xs text-muted-foreground">
      {LABELS[state]}
      <Switch
        size="sm"
        aria-label="Assistant"
        checked={state === "on" || state === "starting"}
        disabled={!isAdmin || state === "processing" || switchModel.isPending}
        onCheckedChange={(isOn) => switchModel.mutate(isOn)}
      />
    </label>
  );
}
