/** Minimal reader for the API's OpenAPI document: turns a component schema into a field tree. */

export interface JsonSchema {
  type?: string | string[];
  format?: string;
  title?: string;
  description?: string;
  $ref?: string;
  anyOf?: JsonSchema[];
  oneOf?: JsonSchema[];
  allOf?: JsonSchema[];
  items?: JsonSchema;
  properties?: Record<string, JsonSchema>;
  additionalProperties?: boolean | JsonSchema;
  required?: string[];
  enum?: (string | number)[];
  const?: string | number;
  default?: unknown;
  example?: unknown;
  examples?: unknown[];
}

export interface OpenApiDocument {
  info?: { title?: string; version?: string };
  components: { schemas: Record<string, JsonSchema> };
}

export type FieldKind = "string" | "number" | "boolean" | "date" | "enum" | "object" | "array" | "map" | "any";

export interface SchemaField {
  key: string;
  kind: FieldKind;
  /** What the type column shows: `string`, `EntityType`, `array<Mention>`, `string | number`. */
  label: string;
  nullable: boolean;
  required: boolean;
  description?: string;
  defaultValue?: string;
  /** The field's value in the schema's example record, as text. */
  example?: string;
  enumValues?: string[];
  /** Fields of the object (or of each array item). */
  fields?: SchemaField[];
}

const refName = (ref: string) => ref.split("/").at(-1) ?? ref;

/** The model's name as analysts would read it: `cipher__schemas__…__RelationshipEvidence` → `RelationshipEvidence`. */
export const displayName = (name: string) => (name.split("__").at(-1) ?? name).replace(/Public$/, "");

interface Resolved {
  kind: FieldKind;
  label: string;
  nullable: boolean;
  enumValues?: string[];
  fields?: SchemaField[];
  /** The referenced model's own description, used when the field has none. */
  refDescription?: string;
}

/** `example` is the node's value in the enclosing example record; nested models show their part of it. */
function resolve(
  node: JsonSchema,
  schemas: Record<string, JsonSchema>,
  seen: ReadonlySet<string>,
  example?: unknown
): Resolved {
  const variants = node.anyOf ?? node.oneOf;
  if (variants) {
    const nonNull = variants.filter((v) => v.type !== "null");
    const nullable = nonNull.length < variants.length;
    if (nonNull.length === 1) return { ...resolve(nonNull[0], schemas, seen, example), nullable };
    const parts = nonNull.map((v) => resolve(v, schemas, seen));
    return { kind: "any", label: parts.map((p) => p.label).join(" | "), nullable };
  }
  if (node.allOf?.length === 1) return resolve(node.allOf[0], schemas, seen, example);

  if (node.$ref) {
    const name = refName(node.$ref);
    const target = schemas[name];
    if (!target) return { kind: "any", label: displayName(name), nullable: false };
    const refDescription = target.description;
    if (target.enum) {
      const enumValues = target.enum.map(String);
      return { kind: "enum", label: displayName(name), nullable: false, enumValues, refDescription };
    }
    if (target.properties && !seen.has(name)) {
      return {
        kind: "object",
        label: displayName(name),
        nullable: false,
        fields: schemaFields(name, schemas, new Set([...seen, name]), example),
        refDescription,
      };
    }
    return { kind: "object", label: displayName(name), nullable: false, refDescription };
  }

  if (node.enum) return { kind: "enum", label: "enum", nullable: false, enumValues: node.enum.map(String) };
  if (node.const !== undefined)
    return { kind: "enum", label: "const", nullable: false, enumValues: [String(node.const)] };

  switch (node.type) {
    case "array": {
      const item = node.items
        ? resolve(node.items, schemas, seen, Array.isArray(example) ? example[0] : undefined)
        : { kind: "any" as const, label: "any", nullable: false };
      return {
        kind: "array",
        label: `array<${item.label}>`,
        nullable: false,
        enumValues: item.enumValues,
        fields: item.fields,
        refDescription: "refDescription" in item ? item.refDescription : undefined,
      };
    }
    case "object": {
      if (node.properties) {
        return {
          kind: "object",
          label: "object",
          nullable: false,
          fields: propertiesToFields(node, schemas, seen, example),
        };
      }
      const value =
        typeof node.additionalProperties === "object" ? resolve(node.additionalProperties, schemas, seen).label : "any";
      return { kind: "map", label: `map<string, ${value}>`, nullable: false };
    }
    case "string":
      if (node.format === "date") return { kind: "date", label: "date", nullable: false };
      if (node.format === "date-time") return { kind: "date", label: "datetime", nullable: false };
      return { kind: "string", label: "string", nullable: false };
    case "integer":
      return { kind: "number", label: "integer", nullable: false };
    case "number":
      return { kind: "number", label: "number", nullable: false };
    case "boolean":
      return { kind: "boolean", label: "boolean", nullable: false };
    default:
      return { kind: "any", label: "any", nullable: false };
  }
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Null, `[]` and `{}` say nothing worth a cell. */
function isBlank(value: unknown): boolean {
  if (value === undefined || value === null) return true;
  if (Array.isArray(value)) return value.length === 0;
  return isRecord(value) && Object.keys(value).length === 0;
}

const formatDefault = (value: unknown) => (isBlank(value) ? undefined : JSON.stringify(value));

function formatExample(value: unknown): string | undefined {
  if (isBlank(value)) return undefined;
  return typeof value === "string" ? value : JSON.stringify(value);
}

function propertiesToFields(
  node: JsonSchema,
  schemas: Record<string, JsonSchema>,
  seen: ReadonlySet<string>,
  example: unknown = node.example
): SchemaField[] {
  const required = new Set(node.required ?? []);
  const record = isRecord(example) ? example : {};
  return Object.entries(node.properties ?? {}).map(([key, property]) => {
    const value = property.examples?.[0] ?? property.example ?? record[key];
    const { refDescription, ...resolved } = resolve(property, schemas, seen, value ?? undefined);
    return {
      key,
      ...resolved,
      required: required.has(key),
      description: property.description ?? refDescription,
      defaultValue: formatDefault(property.default),
      example: formatExample(value),
    };
  });
}

/** The fields of component `name`, nested models expanded (each model at most once per path). */
export function schemaFields(
  name: string,
  schemas: Record<string, JsonSchema>,
  seen: ReadonlySet<string> = new Set([name]),
  example?: unknown
): SchemaField[] {
  const schema = schemas[name];
  return schema ? propertiesToFields(schema, schemas, seen, example) : [];
}

/** Values a model produced rather than read from the data -- marked in the annotation colour. */
const MODEL_OUTPUT = /embedding|confidence|similarity|score|predicted/i;
export const isModelOutput = (key: string) => MODEL_OUTPUT.test(key);
