"use client";

import {
  EnvironmentVariable,
  EnvironmentVariables,
  EnvironmentVariablesContent,
  EnvironmentVariablesHeader,
  EnvironmentVariablesTitle,
  EnvironmentVariablesToggle,
} from "@/components/ai-elements/environment-variables";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { KeyRoundIcon } from "lucide-react";
import { useState } from "react";
import { useAgentConfig } from "../api";
import { useChatStore } from "../hooks/use-chat-store";
import { useModelOptions } from "../hooks/use-model-options";
import { PROVIDER_LABELS } from "../lib/models";

/**
 * The API key for the chosen model's provider. Hidden for the local model, which needs none;
 * the server's own key is used when it has one, so this is only for providers it can't cover.
 */
export function ApiKeyPopover() {
  const { keys, model: storedModel, setKey } = useChatStore();
  const { effectiveModel } = useModelOptions();
  const { data: agentConfig } = useAgentConfig();
  const model = effectiveModel(storedModel);
  const provider = model.split(":")[0];
  const serverHasKey = agentConfig?.models.find((m) => m.id === model)?.hasKey ?? false;
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");

  if (provider === "local") return null;
  const label = PROVIDER_LABELS[provider] ?? provider;
  const missing = !serverHasKey && !keys[provider];

  const handleOpenChange = (next: boolean) => {
    if (next) setDraft(keys[provider] ?? "");
    setOpen(next);
  };
  const save = () => {
    setKey(provider, draft);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={`${label} API key`}
              className={cn(
                "flex size-8 items-center justify-center rounded-full text-foreground/70 transition-colors duration-150 hover:bg-foreground/5 hover:text-foreground",
                missing && "text-destructive hover:text-destructive"
              )}
            >
              <KeyRoundIcon className="size-3.5" />
            </button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent>{missing ? `${label} needs an API key` : `${label} API key`}</TooltipContent>
      </Tooltip>
      <PopoverContent className="w-96 space-y-4 p-4" align="start" side="top">
        <div className="space-y-1.5">
          <Label htmlFor="chat-api-key">{label} API key</Label>
          <Input
            id="chat-api-key"
            type="password"
            placeholder={serverHasKey ? "Server has a key — leave blank to use it" : `Enter ${label} key...`}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => event.key === "Enter" && save()}
          />
          <p className="text-xs text-muted-foreground">
            {serverHasKey
              ? "The server already has a key for this model and uses it automatically."
              : "Stored in this browser only."}
          </p>
        </div>
        {Object.values(keys).some(Boolean) && (
          <EnvironmentVariables>
            <EnvironmentVariablesHeader>
              <EnvironmentVariablesTitle>Saved keys</EnvironmentVariablesTitle>
              <EnvironmentVariablesToggle />
            </EnvironmentVariablesHeader>
            <EnvironmentVariablesContent>
              {Object.entries(keys).flatMap(([name, value]) =>
                value ? [<EnvironmentVariable key={name} name={`${name.toUpperCase()}_API_KEY`} value={value} />] : []
              )}
            </EnvironmentVariablesContent>
          </EnvironmentVariables>
        )}
        <Button onClick={save} className="w-full">
          Save
        </Button>
      </PopoverContent>
    </Popover>
  );
}
