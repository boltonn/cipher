import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import { cn } from "@/lib/utils";
import { LayoutGrid, Table2 } from "lucide-react";

export type ListView = "grid" | "table";

const VIEWS = [
  { view: "grid", label: "Card view", Icon: LayoutGrid },
  { view: "table", label: "Table view", Icon: Table2 },
] as const;

/** Cards or a table: the pair of buttons in a list page's header. */
export function ViewToggle({ value, onChange }: { value: ListView; onChange: (view: ListView) => void }) {
  return (
    <ButtonGroup>
      {VIEWS.map(({ view, label, Icon }) => (
        <Button
          key={view}
          variant="outline"
          size="icon"
          onClick={() => onChange(view)}
          aria-label={label}
          aria-pressed={value === view}
          className={cn(
            "h-9 w-9 border-border bg-muted/40",
            value === view
              ? "bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary"
              : "text-muted-foreground hover:text-foreground"
          )}
        >
          <Icon size={14} />
        </Button>
      ))}
    </ButtonGroup>
  );
}
