"use client";

import { menuItem, menuLabel, menuPanel } from "@/components/kokonutui/ai-prompt";
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem } from "@/components/ui/sidebar";
import { useChatStore } from "@/features/chat/hooks/use-chat-store";
import { useModelOptions } from "@/features/chat/hooks/use-model-options";
import { providerIcon } from "@/features/chat/lib/model-icons";
import { PROVIDER_LABELS } from "@/features/chat/lib/models";
import { useMe } from "@/features/users/hooks/use-me";
import { getInitials } from "@/features/users/utils";
import { cn } from "@/lib/utils";
import { type Theme, useTheme } from "@/providers/theme-provider";
import { Menu } from "@base-ui/react/menu";
import { Check, ChevronRight, ChevronsUpDown, Monitor, Moon, Settings, Sun } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

const THEMES: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

const row = cn(menuItem, "gap-2.5 rounded-lg px-2 py-1.5 text-xs");
const iconSlot = "flex size-4 shrink-0 items-center justify-center [&_svg]:size-3.5";

function RadioRow({ value, icon, label, hint }: { value: string; icon: ReactNode; label: string; hint?: string }) {
  return (
    <Menu.RadioItem value={value} closeOnClick className={row}>
      <span className={iconSlot}>{icon}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-foreground">{label}</span>
        {hint && <span className="block truncate text-[11px] text-foreground/45">{hint}</span>}
      </span>
      <Menu.RadioItemIndicator keepMounted className="data-unchecked:invisible">
        <Check aria-hidden="true" className="size-3.5 text-foreground" />
      </Menu.RadioItemIndicator>
    </Menu.RadioItem>
  );
}

function SubmenuTrigger({ icon, label, value }: { icon: ReactNode; label: string; value: string }) {
  return (
    <Menu.SubmenuTrigger className={cn(row, "data-popup-open:bg-muted")}>
      <span className={iconSlot}>{icon}</span>
      <span className="text-foreground">{label}</span>
      <span className="ml-auto max-w-32 truncate text-foreground/45">{value}</span>
      <ChevronRight aria-hidden="true" className="size-3.5 shrink-0 opacity-50" />
    </Menu.SubmenuTrigger>
  );
}

function Submenu({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <Menu.Portal>
      <Menu.Positioner side="right" align="end" sideOffset={6} className="z-50">
        <Menu.Popup className={cn(menuPanel, "max-h-(--available-height) overflow-y-auto", className)}>
          {children}
        </Menu.Popup>
      </Menu.Positioner>
    </Menu.Portal>
  );
}

/** The signed-in analyst, opening onto the chat model, theme and settings. */
export function SidebarAccountMenu() {
  const { data: user, isLoading } = useMe();
  const { model: storedModel, setModel } = useChatStore();
  const { options, effectiveModel, describe } = useModelOptions();
  const { theme, setTheme } = useTheme();
  const model = effectiveModel(storedModel);
  const current = options.find((option) => option.id === model);
  const providers = Object.keys(PROVIDER_LABELS).filter((provider) => options.some((m) => m.provider === provider));
  const currentTheme = THEMES.find((t) => t.value === theme) ?? THEMES[1];

  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <Menu.Root>
          <Menu.Trigger
            render={
              <SidebarMenuButton
                size="lg"
                tooltip={user?.name ?? "Account"}
                className="data-popup-open:bg-sidebar-accent group-data-[collapsible=icon]:justify-center"
              />
            }
          >
            {isLoading ? (
              <div className="size-8 shrink-0 animate-pulse rounded-full bg-muted" />
            ) : (
              <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground">
                {getInitials(user?.name)}
              </div>
            )}
            <div className="flex min-w-0 flex-1 flex-col text-left group-data-[collapsible=icon]:hidden">
              {isLoading ? (
                <>
                  <div className="mb-1 h-3 w-20 animate-pulse rounded bg-muted" />
                  <div className="h-2 w-24 animate-pulse rounded bg-muted" />
                </>
              ) : (
                <>
                  <span className="truncate text-sm font-medium text-foreground">{user?.name || "Unknown user"}</span>
                  <span className="truncate text-xs text-muted-foreground">{user?.email || "No email linked"}</span>
                </>
              )}
            </div>
            <ChevronsUpDown className="size-3.5 shrink-0 opacity-50 group-data-[collapsible=icon]:hidden" />
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Positioner side="right" align="end" sideOffset={8} className="z-50">
              <Menu.Popup className={cn(menuPanel, "w-64")}>
                <Menu.SubmenuRoot>
                  <SubmenuTrigger
                    icon={current && providerIcon(current.provider)}
                    label="Model"
                    value={current?.label ?? model}
                  />
                  <Submenu className="w-72">
                    <Menu.RadioGroup value={model} onValueChange={(value: string) => setModel(value)}>
                      {providers.map((provider) => (
                        <Menu.Group key={provider}>
                          <Menu.GroupLabel className={menuLabel}>{PROVIDER_LABELS[provider]}</Menu.GroupLabel>
                          {options
                            .filter((option) => option.provider === provider)
                            .map((option) => (
                              <RadioRow
                                key={option.id}
                                value={option.id}
                                icon={providerIcon(option.provider)}
                                label={option.label}
                                hint={describe(option)}
                              />
                            ))}
                        </Menu.Group>
                      ))}
                    </Menu.RadioGroup>
                  </Submenu>
                </Menu.SubmenuRoot>
                <Menu.SubmenuRoot>
                  <SubmenuTrigger icon={<currentTheme.icon />} label="Theme" value={currentTheme.label} />
                  <Submenu className="w-40">
                    <Menu.RadioGroup value={theme} onValueChange={(value: Theme) => setTheme(value)}>
                      {THEMES.map((t) => (
                        <RadioRow key={t.value} value={t.value} icon={<t.icon />} label={t.label} />
                      ))}
                    </Menu.RadioGroup>
                  </Submenu>
                </Menu.SubmenuRoot>
                <Menu.Separator className="my-1 h-px bg-border" />
                <Menu.LinkItem render={<Link href="/settings" />} className={row}>
                  <span className={iconSlot}>
                    <Settings />
                  </span>
                  <span className="text-foreground">Settings</span>
                </Menu.LinkItem>
              </Menu.Popup>
            </Menu.Positioner>
          </Menu.Portal>
        </Menu.Root>
      </SidebarMenuItem>
    </SidebarMenu>
  );
}
