import { apiClient } from "@/lib/api-client";
import type { OpenApiDocument } from "./lib/openapi";

export const docsService = {
  /** The API's own OpenAPI document: every model, field and field description, as served. */
  getOpenApi: async (): Promise<OpenApiDocument> => (await apiClient.get<OpenApiDocument>("/openapi.json")).data,
};
