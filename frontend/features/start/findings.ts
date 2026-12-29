import type { PlanRun, StepFinding } from "@/features/runs/types";

const number = (count: number) => count.toLocaleString();
const some = (count: number, one: string, many = `${one}s`) => `${number(count)} ${count === 1 ? one : many}`;

function percent({ count, total }: StepFinding): string {
  if (!total) return "";
  const share = (count / total) * 100;
  return count && share < 1 ? " (under 1%)" : ` (${count < total ? Math.min(Math.round(share), 99) : 100}%)`;
}

/** `26,891 of 28,982 files (93%)`. */
const outOf = (finding: StepFinding, one: string, many?: string) =>
  `${number(finding.count)} of ${some(finding.total ?? 0, one, many)}${percent(finding)}`;

type Found = Record<string, StepFinding>;
type Parts = (string | false)[];

export const NOTHING_FOUND = "None found";

/** What each analytic's counts say, the most telling first. */
const WORDS: Record<string, (found: Found) => Parts> = {
  textExtraction: ({ filesWithText, attachments, scannedFiles }) => [
    `Text in ${outOf(filesWithText, "file")}`,
    attachments.count > 0 && `${some(attachments.count, "attachment")} saved`,
    scannedFiles.count > 0 && `${some(scannedFiles.count, "file")} with scanned pages`,
  ],
  ocr: ({ filesWithText }) => [`Text in ${outOf(filesWithText, "file")}`],
  imageExtraction: ({ images, documentsWithImages }) => [
    images.count > 0 && `${some(images.count, "image")}, from ${outOf(documentsWithImages, "document")}`,
  ],
  imageEmbedding: ({ images, imagesWithText, imagesLikeIds, imagesLikeEmblems }) => [
    `${some(images.count, "image")} to search`,
    imagesWithText.count > 0 && `${number(imagesWithText.count)} seem to show text`,
    imagesLikeIds.count > 0 && `${number(imagesLikeIds.count)} an identity document`,
    imagesLikeEmblems.count > 0 && `${number(imagesLikeEmblems.count)} an emblem`,
  ],
  textEmbedding: ({ passages }) => [`${some(passages.count, "passage")} to search`],
  languageDetection: ({ languages, filesNotInEnglish }) => [
    languages.count > 0 && some(languages.count, "language"),
    filesNotInEnglish.count > 0 && `${outOf(filesNotInEnglish, "file")} not in English`,
  ],
  tableExtraction: ({ tableLayouts, toReview }) => [
    tableLayouts.count > 0 && some(tableLayouts.count, "kind of table", "kinds of table"),
    toReview.count > 0 && `${number(toReview.count)} to confirm`,
  ],
  contactExtraction: ({ contacts }) => [contacts.count > 0 && some(contacts.count, "contact")],
  selectorExtraction: ({ emailAddresses, phoneNumbers, otherSelectors }) => [
    emailAddresses.count > 0 && some(emailAddresses.count, "email address", "email addresses"),
    phoneNumbers.count > 0 && some(phoneNumbers.count, "phone number"),
    otherSelectors.count > 0 && `${number(otherSelectors.count)} others`,
  ],
  entityExtraction: ({ personNames, organizationNames, placeNames }) => [
    personNames.count > 0 && some(personNames.count, "person name"),
    organizationNames.count > 0 && some(organizationNames.count, "organization name"),
    placeNames.count > 0 && some(placeNames.count, "place name"),
  ],
  relationshipExtraction: ({ emailLinks }) => [
    emailLinks.count > 0 && `${some(emailLinks.count, "link")} from one address to another`,
  ],
  signatureExtraction: ({ emailsWithSignature }) => [
    emailsWithSignature.count > 0 && `Read in ${outOf(emailsWithSignature, "email")}`,
  ],
  eventExtraction: ({ events }) => [events.count > 0 && some(events.count, "event")],
  exifLocation: ({ photosWithLocation }) => [
    photosWithLocation.count > 0 && `Location in ${outOf(photosWithLocation, "photo")}`,
  ],
  faceDetection: ({ faces, imagesWithFaces }) => [
    faces.count > 0 && `${some(faces.count, "face")}, in ${outOf(imagesWithFaces, "image")}`,
  ],
  faceMatching: ({ facesWithSuggestion, knownPeople }) => [
    facesWithSuggestion.count > 0 &&
      `${outOf(facesWithSuggestion, "face")} may be one of ${some(knownPeople.count, "known person", "known people")}`,
  ],
  faceClustering: ({ groupedPeople, facesGrouped }) => [
    groupedPeople.count > 0 && `${some(groupedPeople.count, "person", "people")}, from ${outOf(facesGrouped, "face")}`,
  ],
  plateDetection: ({ plates }) => [plates.count > 0 && some(plates.count, "license plate")],
  identityDocument: ({ identityDocuments, identityDocumentsVerified }) => [
    identityDocuments.count > 0 && some(identityDocuments.count, "identity document"),
    !!identityDocumentsVerified.total &&
      `${number(identityDocumentsVerified.count)} of ${identityDocumentsVerified.total} with code lines passed their check`,
  ],
  emblemDetection: ({ emblems }) => [emblems.count > 0 && some(emblems.count, "emblem")],
  emblemMatching: ({ emblemsWithSuggestion, suggestedOwners }) => [
    emblemsWithSuggestion.count > 0 &&
      `${outOf(emblemsWithSuggestion, "emblem")} may belong to ${some(suggestedOwners.count, "organization")}`,
  ],
  textSummarization: ({ summaries }) => [summaries.count > 0 && some(summaries.count, "summary", "summaries")],
  translation: ({ translations }) => [translations.count > 0 && some(translations.count, "text") + " translated"],
  entityResolution: ({ people, organizations, places }) => [
    people.count > 0 && some(people.count, "person", "people"),
    organizations.count > 0 && some(organizations.count, "organization"),
    places.count > 0 && some(places.count, "place"),
  ],
};

/** What a completed step has found, in a line; nothing for one that finds nothing itself, or ran before this was kept. */
export function findingsText({ stepType, status, findings }: PlanRun): string | undefined {
  const words = WORDS[stepType];
  if (status !== "completed" || !findings?.length || !words) return undefined;
  const parts = words(Object.fromEntries(findings.map((finding) => [finding.kind, finding]))).filter(Boolean);
  return parts.length ? parts.join(" · ") : NOTHING_FOUND;
}
