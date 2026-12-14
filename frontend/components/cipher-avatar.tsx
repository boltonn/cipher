import Image from "next/image";
import { cn } from "@/lib/utils";

const SIZES = { xs: 20, sm: 28, md: 40, lg: 64 } as const;

/** CIPHER's assistant avatar (hooded figure). `live` adds a soft glow while the agent is working. */
export function CipherAvatar({
  size = "sm",
  live = false,
  className,
}: {
  size?: keyof typeof SIZES;
  live?: boolean;
  className?: string;
}) {
  const px = SIZES[size];
  return (
    <span
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-black ring-1 ring-primary/30",
        live && "animate-pulse ring-primary/70",
        className
      )}
      style={{ width: px, height: px }}
    >
      <Image src="/cipher-avatar-256.webp" alt="CIPHER" width={px} height={px} className="size-[88%] object-contain" />
    </span>
  );
}
