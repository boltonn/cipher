import { cn } from "@/lib/utils";
import Image from "next/image";

/** The logo and name, as they open the sidebar. `textClassName` hides the name where only the logo fits. */
export function CipherWordmark({ textClassName }: { textClassName?: string }) {
  return (
    <span className="flex items-center gap-2.5">
      <span className="relative h-8 w-8 shrink-0">
        <Image src="/cipher-logo-256.png" alt="Cipher.ai logo" fill className="object-contain" priority sizes="32px" />
      </span>
      <span className={cn("text-[15px] font-semibold tracking-[0.18em] text-primary", textClassName)}>CIPHER</span>
    </span>
  );
}
