"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCreateDeck } from "@/features/datasets/api";
import { DeckCreateSchema } from "@/features/datasets/types";
import { Layers, Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

const FIELD_LABEL = "text-[11px] uppercase tracking-wide text-muted-foreground";

/** Anyone can start a deck (a dataset of curated knowledge); they become its first member. */
export function NewDeckButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen(true)}
        className="h-9 border-border bg-muted/40 text-muted-foreground hover:border-primary/40 hover:bg-primary/10 hover:text-primary"
      >
        <Layers size={14} className="mr-1.5" />
        New deck
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="border-border bg-card sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-xs font-semibold uppercase tracking-wide text-foreground">
              New deck
            </DialogTitle>
          </DialogHeader>
          <DeckForm key={String(open)} onDone={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  );
}

function DeckForm({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [nameErrors, setNameErrors] = useState<string[]>([]);
  const createDeck = useCreateDeck((deck) => {
    onDone();
    router.push(`/datasets/${deck.id}`);
  });

  const handleSubmit = () => {
    const result = DeckCreateSchema.safeParse({ name: name.trim(), description: description.trim() || undefined });
    if (!result.success) {
      setNameErrors(result.error.flatten().fieldErrors.name ?? []);
      return;
    }
    setNameErrors([]);
    createDeck.mutate(result.data);
  };

  return (
    <>
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          A deck collects knowledge — people, organizations, places and how they connect — from any dataset. Its members
          can see everything in it.
        </p>
        <Field data-invalid={nameErrors.length > 0}>
          <FieldLabel htmlFor="new-deck-name" className={FIELD_LABEL}>
            Name
          </FieldLabel>
          <Input
            id="new-deck-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
            aria-invalid={nameErrors.length > 0}
            placeholder="e.g. Wexley family"
            className="border-border bg-muted/40 text-sm"
          />
          <FieldError errors={nameErrors.map((message) => ({ message }))} />
        </Field>
        <Field>
          <FieldLabel htmlFor="new-deck-description" className={FIELD_LABEL}>
            Description
          </FieldLabel>
          <Textarea
            id="new-deck-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="What does it collect, and why?"
            className="min-h-20 border-border bg-muted/40 text-sm"
          />
        </Field>
      </div>
      <DialogFooter>
        <Button variant="ghost" onClick={onDone} className="text-muted-foreground">
          Cancel
        </Button>
        <Button onClick={handleSubmit} disabled={createDeck.isPending} className="gap-2 bg-primary hover:bg-primary">
          {createDeck.isPending && <Loader2 size={14} className="animate-spin" />}
          Create deck
        </Button>
      </DialogFooter>
    </>
  );
}
