"use client";

import { SidebarAccountMenu } from "@/components/sidebar-account-menu";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar";
import { useIsMenuHidden, useStartStatus } from "@/features/start/hooks/use-start";
import { useIsAdmin } from "@/features/users/hooks/use-me";
import { NAV, type NavItem } from "@/lib/nav";
import { cn } from "@/lib/utils";
import { ChevronRight } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

type Tone = "default" | "admin";

const TONES: Record<Tone, { button: string; bar: string; sub: string; subButton: string }> = {
  default: {
    button: "text-muted-foreground hover:bg-primary/10 hover:text-foreground data-[active=true]:text-primary",
    bar: "bg-primary",
    sub: "",
    subButton:
      "text-muted-foreground hover:bg-primary/10 hover:text-foreground data-[active=true]:font-medium data-[active=true]:text-primary [&>svg]:text-current!",
  },
  admin: {
    button: "text-admin hover:bg-admin/10 hover:text-admin data-[active=true]:text-admin",
    bar: "bg-admin",
    sub: "border-admin/25",
    subButton:
      "text-muted-foreground hover:bg-admin/10 hover:text-admin data-[active=true]:bg-admin/15 data-[active=true]:font-medium data-[active=true]:text-admin [&>svg]:text-current!",
  },
};

const ADMIN_ITEM: NavItem = { ...NAV.admin, children: NAV.adminPages };

function isItemActive(pathname: string, itemUrl: string) {
  if (itemUrl === "/") return pathname === "/";
  return pathname === itemUrl || pathname.startsWith(`${itemUrl}/`);
}

/** Open while you're in the section; a manual toggle holds until you enter or leave it. */
function useSectionOpen(inSection: boolean) {
  const [toggle, setToggle] = useState<{ inSection: boolean; open: boolean } | null>(null);
  const open = toggle?.inSection === inSection ? toggle.open : inSection;
  return [open, (next: boolean) => setToggle({ inSection, open: next })] as const;
}

function MenuItem({ item, pathname, tone = "default" }: { item: NavItem; pathname: string; tone?: Tone }) {
  const children = item.children ?? [];
  const onChild = children.some((child) => isItemActive(pathname, child.url));
  const isActive = !onChild && isItemActive(pathname, item.url);
  const [open, setOpen] = useSectionOpen(onChild || isActive);
  const { state } = useSidebar();
  const isCollapsed = state === "collapsed";
  const styles = TONES[tone];

  return (
    <Collapsible asChild open={open} onOpenChange={setOpen}>
      <SidebarMenuItem>
        <SidebarMenuButton
          asChild
          isActive={isActive}
          tooltip={item.title}
          className={cn(
            "relative h-9 overflow-hidden transition-colors duration-200 ease-out data-[active=true]:font-medium",
            styles.button,
            isActive && (isCollapsed ? "bg-primary/15!" : "bg-transparent!"),
            "group-data-[collapsible=icon]:size-9! group-data-[collapsible=icon]:p-0!"
          )}
        >
          <Link
            href={item.url}
            className="flex items-center gap-2.5 px-2 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:px-0"
          >
            <div
              className={cn(
                "absolute left-0 top-0 h-full w-0.5 transition-opacity duration-200 group-data-[collapsible=icon]:hidden",
                styles.bar,
                isActive ? "opacity-100" : "opacity-0"
              )}
            />
            <item.icon className="ml-1.5 h-4.5 w-4.5 shrink-0 group-data-[collapsible=icon]:ml-0" />
            <span className="text-sm group-data-[collapsible=icon]:hidden">{item.title}</span>
          </Link>
        </SidebarMenuButton>
        {children.length > 0 && (
          <>
            <CollapsibleTrigger asChild>
              <SidebarMenuAction
                aria-label={open ? `Collapse ${item.title}` : `Expand ${item.title}`}
                className="size-6 text-muted-foreground hover:bg-transparent hover:text-foreground"
              >
                <ChevronRight className={cn("transition-transform duration-200", open && "rotate-90")} />
              </SidebarMenuAction>
            </CollapsibleTrigger>
            <CollapsibleContent className="overflow-hidden data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down">
              <SidebarMenuSub className={styles.sub}>
                {children.map((child) => (
                  <SidebarMenuSubItem key={child.url}>
                    <SidebarMenuSubButton
                      asChild
                      isActive={isItemActive(pathname, child.url)}
                      className={styles.subButton}
                    >
                      <Link href={child.url}>
                        <child.icon />
                        <span>{child.title}</span>
                      </Link>
                    </SidebarMenuSubButton>
                  </SidebarMenuSubItem>
                ))}
              </SidebarMenuSub>
            </CollapsibleContent>
          </>
        )}
      </SidebarMenuItem>
    </Collapsible>
  );
}

const data = {
  main: [NAV.home],
  groups: [
    { label: "Find", items: NAV.find },
    { label: "Knowledge", items: NAV.knowledge },
    { label: "Manage", items: NAV.manage },
  ],
  help: NAV.help.filter((item) => item.url !== "/settings"),
};

export function AppSidebar() {
  const pathname = usePathname();
  const isAdmin = useIsAdmin();
  const { data: startStatus } = useStartStatus();
  const isMenuHidden = useIsMenuHidden();

  if (isMenuHidden) return null;

  return (
    <Sidebar variant="inset" className="dark night-rail" collapsible="icon">
      {/* Header */}
      <SidebarHeader className="h-14 justify-center px-3 bg-sidebar/85 group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:items-center">
        <Link href="/" className="flex items-center gap-2.5 group transition-opacity hover:opacity-80">
          <div className="relative h-8 w-8 shrink-0">
            <Image
              src="/cipher-logo-256.png"
              alt="Cipher.ai logo"
              fill
              className="object-contain"
              priority
              sizes="32px"
            />
          </div>
          <span className="text-[15px] font-semibold tracking-[0.18em] text-primary group-data-[collapsible=icon]:hidden">
            CIPHER
          </span>
        </Link>
      </SidebarHeader>

      <SidebarContent className="gap-0 py-2 bg-sidebar/85 border-border">
        {/* Group 1: Home (Isolated for emphasis) */}
        <SidebarGroup>
          <SidebarMenu>
            {data.main.map((item) => (
              <MenuItem key={item.title} item={item} pathname={pathname} />
            ))}
            {startStatus?.isAvailable && <MenuItem item={NAV.start} pathname={pathname} />}
          </SidebarMenu>
        </SidebarGroup>

        {data.groups.map((group) => (
          <SidebarGroup key={group.label}>
            <SidebarGroupLabel className="text-muted-foreground">{group.label}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {group.items.map((item) => (
                  <MenuItem key={item.title} item={item} pathname={pathname} />
                ))}
                {group.label === "Manage" && isAdmin && <MenuItem item={ADMIN_ITEM} pathname={pathname} tone="admin" />}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}

        <SidebarGroup className="mt-auto">
          <SidebarGroupLabel className="text-muted-foreground">Help</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {data.help.map((item) => (
                <MenuItem key={item.title} item={item} pathname={pathname} />
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter className="p-2">
        <SidebarAccountMenu />
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
