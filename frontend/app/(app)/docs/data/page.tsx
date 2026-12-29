import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FiletypeRegistry } from "@/features/docs/components/filetype-registry";
import { FiletypingSteps } from "@/features/docs/components/filetyping-steps";
import { SectionTitle } from "@/features/docs/components/section-title";
import { DocsIntro } from "@/features/docs/components/docs-intro";
import {
  Archive,
  CalendarDays,
  FileCode,
  Files,
  FileText,
  HelpCircle,
  IdCard,
  ImageIcon,
  Mail,
  ScanSearch,
  Table2,
} from "lucide-react";
import type { ReactNode } from "react";

const FILETYPES: {
  name: string;
  icon: ReactNode;
  description: string;
  extensions: string[];
  handler: string;
}[] = [
  {
    name: "Documents",
    icon: <FileText size={16} />,
    description:
      "Office files and PDFs -- extracted, OCR'd where pages are scanned, chunked, and embedded for keyword and semantic search.",
    extensions: [".pdf", ".docx", ".doc", ".pptx", ".ppt", ".json"],
    handler: "pyxberg · pyocr → clir",
  },
  {
    name: "Emails",
    icon: <Mail size={16} />,
    description:
      "Headers, participants, body, and attachments (split back out as child files). Headers feed selectors and directed emailed edges between addresses; the sender's email signature feeds who they work for, in which unit, and their work phone / address.",
    extensions: [".eml", ".msg"],
    handler: "pyparse → clir",
  },
  {
    name: "Contacts",
    icon: <IdCard size={16} />,
    description:
      "vCards parsed into contact records, then into name and selector mentions (with member_of for organizations) for entity resolution.",
    extensions: [".vcf"],
    handler: "pyparse → mentions",
  },
  {
    name: "Calendars",
    icon: <CalendarDays size={16} />,
    description:
      "Calendar entries become events with participants and places, linked to entities and locations once resolved.",
    extensions: [".ics"],
    handler: "pyparse → events",
  },
  {
    name: "Images",
    icon: <ImageIcon size={16} />,
    description:
      "Embedded for image-to-image and text-to-image search, scanned for faces (matched or clustered into persons), license plates and identity documents, OCR'd when they carry text, and mapped from EXIF GPS.",
    extensions: [".jpg", ".png", ".gif", ".tiff", ".webp", ".heic"],
    handler: "setfitcv · face · pyalpr · pyiddoc",
  },
  {
    name: "Tables",
    icon: <Table2 size={16} />,
    description:
      "Spreadsheets and delimited files are profiled without loading them whole; each column is typed onto the ontology (names, dates of birth, phones, amounts, …) and, once an analyst verifies the mapping, rows become mentions and relationships.",
    extensions: [".csv", ".tsv", ".xlsx", ".xls", ".ods", ".parquet", ".jsonl"],
    handler: "pytabular → map-tables / emit-tables",
  },
  {
    name: "Archives",
    icon: <Archive size={16} />,
    description:
      "Unpacked into member files (nested archives pass by pass), each staged like any other file with the archive as its parent; encrypted members are tried with each password in the passwords file. Compressed single files decode in place.",
    extensions: [".zip", ".tar.gz", ".7z", ".rar", ".iso", ".gz"],
    handler: "pyarchive (sandboxed 7-Zip)",
  },
  {
    name: "Plain text and code",
    icon: <FileCode size={16} />,
    description:
      "Plain text, markup, config files and source code in about a hundred languages: typed and browsable, and code is summarized. No extracted text by default, so not in text search until extract-text reads the group or single filetypes (--filetype markdown).",
    extensions: [".txt", ".md", ".rtf", ".ini", ".html", ".py", ".js"],
    handler: "filetyper · pyxberg (opt-in) · pyprompt summary",
  },
  {
    name: "Everything else",
    icon: <HelpCircle size={16} />,
    description:
      "Audio, video, executables, fonts, system files and anything Magika and the heuristics can't confidently bucket still get hashed, typed, sized, and made browsable -- nothing silently drops out of the dataset.",
    extensions: [".mp4", ".wav", ".exe", ".ttf", "other / binary"],
    handler: "filetyper",
  },
];

export default function DocsDataPage() {
  return (
    <>
      <DocsIntro title="What it ingests">
        <p>
          Every file is typed into a filetype group on staging; these are the groups and what happens to each.
          Extensions shown are representative, not exhaustive.
        </p>
      </DocsIntro>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {FILETYPES.map((ft) => (
          <Card key={ft.name} className="ring-foreground/10">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-foreground">
                <span className="text-primary">{ft.icon}</span>
                {ft.name}
              </CardTitle>
              <CardDescription>{ft.description}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <div className="flex flex-wrap gap-1.5">
                {ft.extensions.map((ext) => (
                  <span
                    key={ext}
                    className="rounded border border-border bg-foreground/[0.03] px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
                  >
                    {ext}
                  </span>
                ))}
              </div>
              <div className="border-t border-dashed border-border pt-2.5 font-mono text-[11px] text-muted-foreground">
                handled by <span className="font-semibold text-primary">{ft.handler}</span>
              </div>
            </CardContent>
          </Card>
        ))}
      </div>
      <section className="mt-12">
        <SectionTitle
          id="identify"
          icon={ScanSearch}
          title="How files are identified"
          info="A file's name can be wrong or missing, so staging checks what each file really is, in this order."
        />
        <FiletypingSteps />
      </section>
      <section className="mt-12">
        <SectionTitle
          id="file-types"
          icon={Files}
          title="Every file type"
          info="All the types staging can identify, and the analytics that read each one without changing any setting."
        />
        <FiletypeRegistry />
      </section>
    </>
  );
}
