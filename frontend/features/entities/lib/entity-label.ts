/** An entity's name for display; a person nobody has named yet (a face cluster) reads "Unnamed person". */
export function entityLabel(displayName: string | null | undefined): string {
  return displayName || "Unnamed person";
}
