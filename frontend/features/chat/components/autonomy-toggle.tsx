"use client";

import { ghostButton, menuItem, menuLabel, menuPanel } from "@/components/kokonutui/ai-prompt";
import { cn } from "@/lib/utils";
import { InfoHint } from "@/features/graph/components/graph-controls";
import { Menu } from "@base-ui/react/menu";
import { Check, ChevronDown, Compass, Zap } from "lucide-react";
import { useChatStore } from "../hooks/use-chat-store";
import type { ChatAutonomy } from "../types";

const OPTIONS: { value: ChatAutonomy; label: string; icon: typeof Compass; description: string }[] = [
  {
    value: "guided",
    label: "Guided",
    icon: Compass,
    description: "Shows its searches before running them and asks which one you mean when names are ambiguous.",
  },
  {
    value: "auto",
    label: "Auto",
    icon: Zap,
    description: "Runs straight through and says what it assumed. Faster, but you steer only afterwards.",
  },
];

const EXPLAINER = (
  <div className="max-w-64 space-y-1.5 text-xs">
    <p>
      <span className="font-medium text-foreground">Guided</span> stops to let you steer: it proposes its searches for
      you to edit or drop, and when a name fits several entries it lists them (each opens in a new tab) for you to tick.
    </p>
    <p>
      <span className="font-medium text-foreground">Auto</span> never stops: it picks the likeliest reading, answers,
      and names what it assumed and what else it found.
    </p>
  </div>
);

/** How often the assistant stops to let the analyst steer: a menu like the model's, with an explainer. */
export function AutonomyToggle() {
  const autonomy = useChatStore((state) => state.autonomy);
  const setAutonomy = useChatStore((state) => state.setAutonomy);
  const current = OPTIONS.find((option) => option.value === autonomy) ?? OPTIONS[0];
  const CurrentIcon = current.icon;
  return (
    <span className="flex items-center">
      <Menu.Root>
        <Menu.Trigger aria-label={`Mode: ${current.label}. Change`} className={cn(ghostButton, "group pr-2")}>
          <CurrentIcon className="size-3.5" />
          <span className="font-medium">{current.label}</span>
          <ChevronDown
            aria-hidden="true"
            className="size-3 opacity-50 transition-transform duration-200 group-data-popup-open:rotate-180"
          />
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Positioner align="start" className="z-50" side="top" sideOffset={8}>
            <Menu.Popup className={cn(menuPanel, "w-72")}>
              <Menu.Group>
                <Menu.GroupLabel className={menuLabel}>Mode</Menu.GroupLabel>
                {OPTIONS.map((option) => (
                  <Menu.Item
                    key={option.value}
                    className={cn(menuItem, "items-start gap-2.5 rounded-lg px-2 py-1.5")}
                    onClick={() => setAutonomy(option.value)}
                  >
                    <option.icon className="mt-0.5 size-3.5 shrink-0" />
                    <span className="min-w-0 flex-1">
                      <span className="block text-xs text-foreground">{option.label}</span>
                      <span className="block text-[11px] text-foreground/45">{option.description}</span>
                    </span>
                    <Check
                      aria-hidden="true"
                      className={cn("mt-0.5 size-3.5 shrink-0", option.value !== autonomy && "invisible")}
                    />
                  </Menu.Item>
                ))}
              </Menu.Group>
            </Menu.Popup>
          </Menu.Positioner>
        </Menu.Portal>
      </Menu.Root>
      <InfoHint text={EXPLAINER} className="-ml-1 mr-1" />
    </span>
  );
}
