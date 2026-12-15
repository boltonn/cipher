import { CLAUDE_ICON } from "@/components/kokonutui/ai-prompt";
import { ChatGptIcon, GoogleGeminiIcon, LaptopIcon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react";
import type { ReactNode } from "react";

/** Provider marks for the model menus. Claude models get Kokonut's own Claude mark. */
const PROVIDER_ICONS: Record<string, IconSvgElement> = {
  openai: ChatGptIcon,
  google: GoogleGeminiIcon,
  local: LaptopIcon,
};

export function providerIcon(provider: string): ReactNode {
  if (provider === "anthropic") return CLAUDE_ICON;
  return PROVIDER_ICONS[provider] && <HugeiconsIcon icon={PROVIDER_ICONS[provider]} />;
}
