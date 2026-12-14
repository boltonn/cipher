import type { RelationshipType } from "@/features/entities/types";
import { Fingerprint, Images, MapPin, MessagesSquare, Network, Users, type LucideIcon } from "lucide-react";

/**
 * Relationship types grouped by what they mean (docs/viewers.md §5): interaction is
 * weighted and dated, affiliation is membership, identity is the selectors an actor uses, co-occurrence is statistical.
 */
export interface RelationshipLayer {
  id: string;
  label: string;
  icon: LucideIcon;
  info: string;
  types: RelationshipType[];
}

export const RELATIONSHIP_LAYERS: RelationshipLayer[] = [
  {
    id: "interaction",
    label: "Interaction",
    icon: MessagesSquare,
    info: "One address, number or account contacted or paid another: emails, calls, messages, payments. Weighted by how often, and dated. People are reached through their selectors.",
    types: ["emailed", "messaged", "called", "paid"],
  },
  {
    id: "affiliation",
    label: "Affiliation and ownership",
    icon: Network,
    info: "Member of a group, employed by an organization, a sub-organization under its parent, owning a company or property.",
    types: ["memberOf", "employedBy", "subOrgOf", "owns"],
  },
  {
    id: "identity",
    label: "Identity",
    icon: Fingerprint,
    info: "The email addresses, phone numbers and accounts a person or organization uses.",
    types: ["hasSelector"],
  },
  {
    id: "personal",
    label: "Family",
    icon: Users,
    info: "Family ties: parent, child, sibling, spouse and other relatives.",
    types: ["familyOf"],
  },
  {
    id: "cooccurrence",
    label: "Co-occurrence",
    icon: Images,
    info: "Appearing in the same photo. Low signal, so it is not walked by default.",
    types: ["appearsInPhotoWith"],
  },
  {
    id: "place",
    label: "Places and events",
    icon: MapPin,
    info: "Where something is (an office in a building, a building in a city), where a person lives, and who took part in an event.",
    types: ["locatedIn", "livesAt", "participantIn"],
  },
];

/** Every type a layer offers: the graph's relationship checklist, all ticked by default. */
export const LAYER_TYPES: RelationshipType[] = RELATIONSHIP_LAYERS.flatMap((layer) => layer.types);
