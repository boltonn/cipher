import type { NormalizedBox } from "@/components/box-layer";
/** Mirrors cipher.schemas.identity.identity_document (camelCase on the wire). */

export const IDENTITY_DOCUMENT_TYPES = [
  "passport",
  "identityCard",
  "residencePermit",
  "visa",
  "travelDocument",
  "drivingLicence",
  "other",
] as const;
export type IdentityDocumentType = (typeof IDENTITY_DOCUMENT_TYPES)[number];

export const IDENTITY_DOCUMENT_TYPE_LABELS: Record<IdentityDocumentType, string> = {
  passport: "Passport",
  identityCard: "Identity card",
  residencePermit: "Residence permit",
  visa: "Visa",
  travelDocument: "Travel document",
  drivingLicence: "Driving licence",
  other: "Other",
};

export type DocumentSex = "female" | "male" | "unspecified";
/** Where a field's value came from: the MRZ, the model reading the printed zone, captions, or an analyst. */
export type FieldSource = "mrz" | "llm" | "ocr" | "user";

export interface DocumentField {
  value?: string | null;
  source: FieldSource;
  /** names of the MRZ checks covering the value */
  checks: string[];
  /** every covering check passed; null when no check covers it */
  isValid?: boolean | null;
  /** what the other source read when MRZ and printed zone disagree */
  otherValue?: string | null;
  /** where the value is printed, on the page shown upright (before `pageTurn`) */
  box?: NormalizedBox | null;
}

export interface MrzCheck {
  check: string;
  line?: number | null;
  start?: number | null;
  end?: number | null;
  digitPosition?: number | null;
  digit?: string | null;
  computed?: string | null;
  isValid: boolean;
}

export interface MrzRepair {
  line: number;
  position: number;
  read: string;
  repaired: string;
}

/** The fields a document states: what an analyst can correct. */
export interface IdentityDocumentFields {
  documentType: IdentityDocumentType;
  issuingCountry?: string | null;
  issuingAuthority?: string | null;
  documentNumber?: string | null;
  personalNumber?: string | null;
  surname?: string | null;
  givenNames?: string | null;
  surnameNative?: string | null;
  givenNamesNative?: string | null;
  nativeScript?: string | null;
  surnameMrz?: string | null;
  givenNamesMrz?: string | null;
  nationality?: string | null;
  dateOfBirth?: string | null;
  sex?: DocumentSex | null;
  placeOfBirth?: string | null;
  dateOfIssue?: string | null;
  dateOfExpiry?: string | null;
  isSpecimen: boolean;
  details: Record<string, string>;
}

export interface IdentityDocument extends IdentityDocumentFields {
  id: string;
  datasetId: string;
  sha256: string;
  pageNumber: number;
  mrzFormat?: string | null;
  mrz?: string | null;
  isMrzValid?: boolean | null;
  isNameTruncated: boolean;
  mrzChecks: MrzCheck[];
  mrzRepairs: MrzRepair[];
  fields: Record<string, DocumentField>;
  model?: string | null;
  faceId?: string | null;
  personId?: string | null;
  isCorrected: boolean;
  dateCorrected?: string | null;
  dateRejected?: string | null;
  dateCreated: string;
  fileId?: string | null;
  filePath?: string | null;
  personName?: string | null;
  /** counter-clockwise quarter turn that shows the page upright (from its portrait) */
  pageTurn: number;
}

export interface IdentityDocumentListParams {
  datasetIds?: string[];
  personId?: string;
  /** Documents on this content (a file's bytes). */
  sha256?: string;
  documentType?: IdentityDocumentType;
  isRejected?: boolean;
  page: number;
  limit: number;
}

export interface IdentityDocumentCorrection {
  fields: IdentityDocumentFields;
  /** camelCase names of the edited fields */
  changed: (keyof IdentityDocumentFields)[];
  /** corrected MRZ lines, re-parsed and re-checked; empty clears it */
  mrz?: string | null;
  /** boxes drawn around fields (page upright; null removes one); each field sent becomes the analyst's */
  boxes?: Partial<Record<keyof IdentityDocumentFields, NormalizedBox | null>>;
}

export interface MrzCheckRequest {
  mrz: string;
  fields?: IdentityDocumentFields | null;
}

/** A parsed MRZ: checks, repairs, what it states, and each given field against its printed check digit. */
export interface MrzCheckResult {
  mrz?: string | null;
  mrzFormat?: string | null;
  isMrzValid?: boolean | null;
  isNameTruncated: boolean;
  mrzChecks: MrzCheck[];
  mrzRepairs: MrzRepair[];
  values: Partial<Record<keyof IdentityDocumentFields, string>>;
  /** `digit` is printed in the MRZ, `computed` comes from the field's value */
  fieldChecks: Partial<Record<keyof IdentityDocumentFields, MrzCheck>>;
  error?: string | null;
}

/** A person whose documents disagree on date of birth, sex or place of birth. */
export interface DocumentConflict {
  personId: string;
  personName?: string | null;
  /** the fields they disagree on: dateOfBirth, sex, placeOfBirth */
  fields: (keyof IdentityDocumentFields)[];
  documents: IdentityDocument[];
  /** lowest similarity between two of the documents' portraits */
  portraitSimilarity?: number | null;
  /** the portraits show one face (a misread or typo); false: two people may have been merged */
  isSameFace?: boolean | null;
}
