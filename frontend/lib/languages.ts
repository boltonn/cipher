const names = new Intl.DisplayNames(["en"], { type: "language" });

/** English name of an ISO 639-1 code (`ru` → Russian); the code itself when the browser doesn't know it. */
export function languageName(code: string): string {
  try {
    return names.of(code) ?? code;
  } catch {
    return code;
  }
}
