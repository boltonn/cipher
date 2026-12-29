import { apiClient } from "@/lib/api-client";
import type { OpenApiDocument } from "./lib/openapi";

/** A kind of file staging can tell apart; mirrors backend `Filetype`. */
export interface Filetype {
  filetype: string;
  filetypeGroup: string;
  mimeType: string | null;
  extensions: string[];
}

export const docsService = {
  /** Every file type staging can identify, whether or not a dataset holds one. */
  getFiletypes: async (): Promise<Filetype[]> => (await apiClient.get<Filetype[]>("/files/filetypes")).data,

  /** The API's own OpenAPI document: every model, field and field description, as served. */
  getOpenApi: async (): Promise<OpenApiDocument> => (await apiClient.get<OpenApiDocument>("/openapi.json")).data,
};
