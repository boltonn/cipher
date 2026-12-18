"use client";

import { PageError, PageLoading } from "@/components/page-loading";
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { cn } from "@/lib/utils";
import { Braces } from "lucide-react";
import { useState } from "react";
import { useOpenApi } from "../hooks/use-openapi";
import { displayName, schemaFields, type OpenApiDocument } from "../lib/openapi";
import { SchemaTable } from "./schema-table";

/** The models an analyst meets in the app, by area; names are the API's component names. */
const SCHEMA_GROUPS: { label: string; names: string[] }[] = [
  { label: "Data", names: ["DatasetPublic", "File", "FileText", "EmailMetadata", "Translation", "TableMapping"] },
  { label: "Images and faces", names: ["ImagePublic", "FacePublic", "FaceMatch", "IdentityDocumentPublic"] },
  {
    label: "Knowledge",
    names: [
      "Entity",
      "Mention",
      "EntityRelationship",
      "Person",
      "Organization",
      "Location",
      "Selector",
      "Group",
      "Vehicle",
      "Event",
    ],
  },
  { label: "Review and work", names: ["CommentPublic", "TagPublic", "SearchRecord", "PlanRun", "User"] },
];

type View = "fields" | "json";

export function SchemaDetail({
  document,
  name,
  fillsHeight = false,
}: {
  document: OpenApiDocument;
  name: string;
  /** Fill the parent's height (desktop): the field table or JSON scrolls, the heading stays. */
  fillsHeight?: boolean;
}) {
  const [view, setView] = useState<View>("fields");
  const schemas = document.components.schemas;
  const schema = schemas[name];
  const fields = schemaFields(name, schemas);

  return (
    <div className={cn("flex min-w-0 flex-col gap-4", fillsHeight && "lg:min-h-0")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h3 className="font-mono text-base font-semibold text-foreground">{displayName(name)}</h3>
          {schema.description && <p className="max-w-2xl text-sm text-muted-foreground">{schema.description}</p>}
          <p className="text-xs text-muted-foreground">
            {fields.length} fields · {fields.filter((f) => f.required).length} required
          </p>
        </div>
        <ButtonGroup>
          {(["fields", "json"] as const).map((option) => (
            <Button
              key={option}
              variant="outline"
              size="sm"
              aria-pressed={view === option}
              onClick={() => setView(option)}
              className={cn(
                "border-border text-xs",
                view === option
                  ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
                  : "bg-muted/40 text-muted-foreground hover:text-foreground"
              )}
            >
              {option === "fields" ? "Fields" : "JSON"}
            </Button>
          ))}
        </ButtonGroup>
      </div>
      {view === "fields" ? (
        <SchemaTable fields={fields} scrollsBody={fillsHeight} />
      ) : (
        <pre
          className={cn(
            "max-h-[36rem] overflow-auto rounded-lg border border-border bg-muted/30 p-4 font-mono text-[12px] leading-relaxed text-muted-foreground",
            fillsHeight && "lg:max-h-none lg:min-h-0 lg:flex-1"
          )}
        >
          {JSON.stringify(schema, null, 2)}
        </pre>
      )}
    </div>
  );
}

/** Every main model as the API serves it -- field names, types and descriptions come from the backend, never copied. */
export function SchemaBrowser({ initialSchema = "Entity" }: { initialSchema?: string }) {
  const openApi = useOpenApi();
  const [selected, setSelected] = useState(initialSchema);

  if (openApi.isPending) return <PageLoading icon={Braces} label="Loading schemas…" />;
  if (openApi.isError) return <PageError title="Couldn’t load the API schemas" onRetry={() => openApi.refetch()} />;

  const schemas = openApi.data.components.schemas;
  const groups = SCHEMA_GROUPS.map((group) => ({ ...group, names: group.names.filter((n) => n in schemas) })).filter(
    (group) => group.names.length > 0
  );
  const current = selected in schemas ? selected : groups[0]?.names[0];

  return (
    <div className="grid grid-cols-1 gap-6 lg:min-h-0 lg:flex-1 lg:grid-cols-[13rem_1fr] lg:grid-rows-[minmax(0,1fr)]">
      <nav className="flex flex-col gap-4 lg:min-h-0 lg:overflow-y-auto">
        {groups.map((group) => (
          <div key={group.label} className="flex flex-col gap-1.5">
            <span className="px-2 text-xs font-semibold text-foreground">{group.label}</span>
            <div className="ml-2 flex flex-col gap-0.5 border-l border-border pl-1.5">
              {group.names.map((name) => (
                <button
                  key={name}
                  type="button"
                  onClick={() => setSelected(name)}
                  className={cn(
                    "rounded-md px-2 py-1 text-left font-mono text-[13px] transition-colors",
                    name === current
                      ? "bg-primary/10 text-primary"
                      : "text-muted-foreground hover:bg-muted/40 hover:text-foreground"
                  )}
                >
                  {displayName(name)}
                </button>
              ))}
            </div>
          </div>
        ))}
      </nav>
      {current && <SchemaDetail key={current} document={openApi.data} name={current} fillsHeight />}
    </div>
  );
}
