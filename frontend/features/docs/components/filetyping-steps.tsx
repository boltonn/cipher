import { Badge } from "@/components/ui/badge";

const Bytes = ({ children }: { children: string }) => (
  <code className="rounded bg-muted px-1 py-px font-mono text-xs text-foreground">{children}</code>
);

const STEPS = [
  {
    title: "Magic bytes",
    text: (
      <>
        Many formats start with a fixed signature, known as magic bytes or a magic number. A PDF starts with{" "}
        <Bytes>%PDF</Bytes> and a JPEG with <Bytes>FF D8 FF</Bytes>, so a PDF renamed to photo.jpg is still identified
        as a PDF. Word, Excel and PowerPoint files all carry the zip signature, <Bytes>PK</Bytes>, and are told apart by
        the files inside them.
      </>
    ),
  },
  {
    title: "File extension",
    text: (
      <>
        Formats without a signature, such as <Bytes>.csv</Bytes> or <Bytes>.py</Bytes>, are identified by their
        extension. It comes second because anyone can rename a file.
      </>
    ),
  },
  {
    title: "Magika",
    isModel: true,
    text: (
      <>
        When neither settles it, or they only say plain text, the file&apos;s first and last bytes are fed through
        Magika, Google&apos;s AI model for identifying file types from content alone. It is most useful where there are
        no magic bytes to find and the extension is missing or wrong: Python code saved as notes.txt, or a CSV export
        named data.bak. It runs on this computer.
      </>
    ),
  },
  {
    title: "Compression and encryption",
    text: (
      <>
        A compressed file is listed as what it holds, so report.csv.gz counts as a CSV. Zip, PDF and Office files that
        need a password are marked as encrypted.
      </>
    ),
  },
];

/** How staging works out what a file is, in the order it tries. */
export function FiletypingSteps() {
  return (
    <ol className="grid gap-x-8 gap-y-5 md:grid-cols-2">
      {STEPS.map(({ title, text, isModel }, index) => (
        <li key={title} className="flex gap-3">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary">
            {index + 1}
          </span>
          <div>
            <h3 className="flex items-center gap-2 text-sm leading-6 font-medium text-foreground">
              {title}
              {isModel && (
                <Badge variant="outline" className="border-annotation/40 bg-annotation/10 text-annotation">
                  AI model
                </Badge>
              )}
            </h3>
            <p className="text-sm leading-relaxed text-muted-foreground">{text}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
