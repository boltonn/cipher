import type { OrganizationSuggestion, SuggestionMethod } from "@/features/organizations/types";

export const METHOD_LABEL: Record<SuggestionMethod, string> = {
  signature: "email signature",
  emailDomain: "email domain",
  llm: "text extraction",
  coMention: "co-mention",
  selectorInference: "shared selector",
  manual: "manual",
  namePrefix: "names",
};

const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

/** One sentence a reviewer can check: why this suggestion exists. */
export function explainSuggestion(s: OrganizationSuggestion): string {
  const who = s.entity.displayName;
  if (s.method === "namePrefix" && s.explanation) {
    const e = s.explanation;
    const domains = e.sharedDomains.length ? `; both use ${e.sharedDomains.join(", ")}` : "";
    return `Its name starts with “${e.prefix}”${e.via === "core" ? `, as ${e.parent}’s does` : ""}${domains}.`;
  }
  if (s.relationshipType === "subOrgOf") {
    return `${who} appears as a unit of ${s.unit.displayName} in ${METHOD_LABEL[s.method]}s.`;
  }
  if (s.method === "emailDomain" && s.explanation) {
    const e = s.explanation;
    const others = e.otherOrganizations.length
      ? ` (${e.otherOrganizations.map((o) => `${o.name} ${o.signatures}`).join(", ")} otherwise)`
      : "";
    const received = e.emailsReceived ?? 0;
    const uses = e.emailsSent
      ? `sends from @${e.domain} (${plural(e.emailsSent, "email")}${received ? `, ${received.toLocaleString()} received` : ""})`
      : `receives mail at @${e.domain} (${plural(received, "email")})`;
    return (
      `${who} ${uses}, and ` +
      `${e.organizationSignatures} of ${plural(e.domainSignatures, "email signature")} from @${e.domain} ` +
      `name ${e.organization}${others}. Their own email signature was never read.`
    );
  }
  return `${s.role ? `${s.role} — ` : ""}read from ${who}'s ${METHOD_LABEL[s.method]}.`;
}
