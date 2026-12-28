import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { AnalyticPicture } from "@/features/datasets/components/analytic-picture";
import { metaFor } from "@/features/datasets/enrichment-steps";
import { ENRICHMENT_TYPES } from "@/features/datasets/request-types";
import { DocsIntro } from "@/features/docs/components/docs-intro";
import { SectionTitle } from "@/features/docs/components/section-title";
import { SERVICES, STAGES, type Service } from "@/features/docs/lib/analytics";
import { cn } from "@/lib/utils";
import { Images } from "lucide-react";

/** Every analytic as a picture: your files in grey, what Cipher finds in them in amber. */
function AnalyticGallery() {
  return (
    <section className="pt-2">
      <SectionTitle
        id="pictures"
        icon={Images}
        title="What each analytic does"
        info="Your files are drawn in grey, and what Cipher finds in them in amber."
      />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {ENRICHMENT_TYPES.map((type) => {
          const { label, Icon, description, note } = metaFor(type);
          return (
            <figure key={type} className="overflow-hidden rounded-lg border border-border bg-card">
              <AnalyticPicture type={type} className="border-b border-border" />
              <figcaption className="px-4 py-3">
                <span className="flex items-center gap-2 text-sm font-medium text-foreground">
                  <Icon className="size-4 text-primary" /> {label}
                </span>
                <span className="mt-1 block text-xs leading-relaxed text-muted-foreground">
                  <span className="text-foreground">{description}</span> {note}
                </span>
              </figcaption>
            </figure>
          );
        })}
      </div>
    </section>
  );
}

export default function DocsAnalyticsPage() {
  return (
    <>
      <DocsIntro title="Analytics services">
        <p>
          Each service is independently deployable and does exactly one job. Run them with the listed{" "}
          <span className="font-mono text-xs text-foreground">cipher</span> commands (order and flags in{" "}
          <span className="font-mono text-xs text-foreground">docs/running-analytics.md</span>
          ); from a dataset page you can request the ones that haven&apos;t run.
        </p>
      </DocsIntro>
      <nav aria-label="Pipeline stages" className="mb-6 flex flex-wrap gap-1.5">
        <a
          href="#pictures"
          className="rounded-md border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
        >
          What each analytic does
        </a>
        {STAGES.map((stage) => (
          <a
            key={stage.id}
            href={`#${stage.id}`}
            className="rounded-md border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
          >
            {stage.title}
          </a>
        ))}
      </nav>
      <AnalyticGallery />
      {STAGES.map((stage) => (
        <section key={stage.id} className="pt-8">
          <SectionTitle id={stage.id} icon={stage.icon} title={stage.title} info={stage.description} />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {stage.services.map((name) => (
              <ServiceCard key={name} svc={SERVICES[name]} />
            ))}
          </div>
        </section>
      ))}
    </>
  );
}

function ServiceCard({ svc }: { svc: Service }) {
  return (
    <Card id={svc.name} className={cn("scroll-mt-20 ring-foreground/10", svc.engines && "sm:col-span-2")}>
      <CardHeader>
        <div className="flex items-start justify-between gap-2">
          <CardTitle className="font-mono text-foreground">{svc.name}</CardTitle>
          <Badge
            className={cn(
              "font-mono text-[11px] uppercase tracking-wide",
              svc.role === "AI/ML"
                ? "border-annotation/40 bg-annotation/10 text-annotation"
                : "border-foreground/15 bg-foreground/5 text-muted-foreground"
            )}
            variant="outline"
          >
            {svc.role}
          </Badge>
        </div>
        <CardDescription>{svc.description}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="rounded-md border border-border bg-foreground/[0.03] px-2.5 py-2 font-mono text-[11px] text-muted-foreground">
          {svc.tech}
        </div>
        {svc.engines && (
          <div className="flex flex-col gap-2">
            <p className="text-xs font-medium text-foreground">When to use which</p>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
              {svc.engines.map((engine) => (
                <div
                  key={engine.name}
                  className="flex flex-col gap-1.5 rounded-md border border-border px-3 py-2.5 text-xs"
                >
                  <span className="font-mono text-foreground">{engine.name}</span>
                  <span className="text-[11px] text-muted-foreground">{engine.runs}</span>
                  <p className="text-muted-foreground">
                    <span className="text-foreground">Use for: </span>
                    {engine.useFor}
                  </p>
                  <p className="text-muted-foreground">
                    <span className="text-foreground">Weaker on: </span>
                    {engine.weakerOn}
                  </p>
                </div>
              ))}
            </div>
            <p className="text-[11px] text-muted-foreground">
              Unsure? Run it on a sample dataset and read a few OCR&apos;d files. Details: docs/running-analytics.md,
              “OCR”.
            </p>
          </div>
        )}
        <div className="flex flex-wrap gap-1.5">
          {svc.commands.map((command) => (
            <span
              key={command}
              className="rounded border border-border px-1.5 py-0.5 font-mono text-[11px] text-foreground"
            >
              cipher {command}
            </span>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
