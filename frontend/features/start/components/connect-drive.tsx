import { CARD } from "@/features/start/components/start-page";
import { cn } from "@/lib/utils";

/** A laptop and a drive joined by a cable, with light running along it. */
function DrivePicture() {
  return (
    <svg viewBox="0 0 440 170" className="w-full max-w-sm" role="img" aria-label="A drive connected to a laptop">
      <defs>
        <linearGradient id="connect-beam" gradientUnits="userSpaceOnUse" x1="84" x2="192">
          <stop offset="0" stopColor="var(--primary)" stopOpacity="0" />
          <stop offset="0.5" stopColor="var(--glow-from)" />
          <stop offset="1" stopColor="var(--primary)" stopOpacity="0" />
        </linearGradient>
        <radialGradient
          id="connect-glow"
          gradientUnits="userSpaceOnUse"
          cx="138"
          cy="72"
          r="58"
          gradientTransform="matrix(1 0 0 0.42 0 41.8)"
        >
          <stop offset="0" stopColor="var(--primary)" stopOpacity="0.55" />
          <stop offset="1" stopColor="var(--primary)" stopOpacity="0" />
        </radialGradient>
      </defs>

      <g fill="none" stroke="var(--muted-foreground)" strokeOpacity="0.55" strokeWidth="1.5" strokeLinejoin="round">
        <rect x="56" y="20" width="164" height="104" rx="9" fill="var(--card)" />
        <rect x="64" y="28" width="148" height="88" rx="4" strokeOpacity="0.25" fill="var(--background)" />
        <path d="M34 132h208l-9 13a7 7 0 0 1-6 3H49a7 7 0 0 1-6-3z" fill="var(--card)" />
        <path d="M118 132h40l-3 5h-34z" strokeOpacity="0.3" />
        <rect x="326" y="100" width="82" height="48" rx="8" fill="var(--card)" />
        <path d="M338 137h34" strokeOpacity="0.3" strokeLinecap="round" />
      </g>
      <rect x="64" y="28" width="148" height="88" rx="4" fill="url(#connect-glow)" />
      <path d="M84 72h108" strokeWidth="2" stroke="url(#connect-beam)" />

      <path d="M240 140h86" stroke="var(--primary)" strokeOpacity="0.25" strokeWidth="1.5" />
      <path
        d="M240 140h86"
        stroke="var(--glow-from)"
        strokeWidth="2"
        strokeLinecap="round"
        strokeDasharray="16 100"
        className="animate-cable"
      />
      <circle cx="395" cy="137" r="2.5" fill="var(--glow-from)" className="animate-pulse" />
    </svg>
  );
}

/** The two shapes of USB port on a laptop. */
function PortPicture({ kind }: { kind: "USB-C" | "USB-A" }) {
  return (
    <span className="flex items-center gap-2.5">
      <svg viewBox="0 0 56 28" className="h-7 w-14 shrink-0" aria-hidden fill="none" stroke="currentColor">
        {kind === "USB-C" ? (
          <>
            <rect x="9" y="7" width="38" height="14" rx="7" strokeWidth="1.5" />
            <path d="M18 14h20" strokeWidth="2.5" strokeLinecap="round" />
          </>
        ) : (
          <>
            <rect x="7" y="5" width="42" height="18" rx="2" strokeWidth="1.5" />
            <path d="M12 11h32" strokeWidth="5" />
          </>
        )}
      </svg>
      <span className="text-xs">{kind}</span>
    </span>
  );
}

/** Shown until a drive is plugged in: how and where to do that. */
export function ConnectDrive() {
  const instructions = [
    {
      title: "Find a free USB port",
      body: "On the side or back of the laptop. A USB-C port is usually the fastest.",
      extra: (
        <span className="mt-3 flex gap-6 text-foreground/80">
          <PortPicture kind="USB-C" />
          <PortPicture kind="USB-A" />
        </span>
      ),
    },
    { title: "Plug in the drive with your files", body: "Leave the Cipher drive where it is: Cipher runs from it." },
    {
      title: "Wait a few seconds",
      body: "The drive shows up here by itself. If it doesn't within a minute, try another port or cable.",
    },
  ];
  return (
    <section
      aria-label="How to connect a drive"
      className={cn(CARD, "grid items-center gap-x-12 gap-y-8 p-8 @4xl:grid-cols-[1fr_1.1fr] @4xl:p-10")}
    >
      <div className="flex flex-col items-center">
        <DrivePicture />
        <p className="mt-6 flex items-center gap-2.5 text-sm text-muted-foreground" role="status">
          <span className="size-2 animate-pulse rounded-full bg-primary" /> Waiting for a drive
        </p>
      </div>
      <ol className="space-y-6">
        {instructions.map(({ title, body, extra }, index) => (
          <li key={title} className="flex gap-4">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
              {index + 1}
            </span>
            <div>
              <p className="text-sm leading-7 font-semibold text-foreground">{title}</p>
              <p className="text-sm leading-relaxed text-muted-foreground">{body}</p>
              {extra}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
