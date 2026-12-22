import type { GraphNodeType, SelectorType } from "@/features/entities/types";
import {
  AtSign,
  Bitcoin,
  Building2,
  CalendarDays,
  Car,
  CarFront,
  Globe,
  CreditCard,
  Fingerprint,
  IdCard,
  Landmark,
  Mail,
  MapPin,
  Package,
  Network,
  Phone,
  Smartphone,
  Wifi,
  User,
  UsersRound,
} from "lucide";

/**
 * Node icons for the graph canvas. Every icon is painted ONCE per page load into a
 * single canvas atlas (synchronous `Path2D` strokes, no image decoding), which
 * the `entity` WebGL program in `graph-programs.ts` samples by index. Nodes carry
 * `icon: number` (from {@link nodeIconIndex}); the disc colour still comes from
 * the node's `color`.
 *
 * To add an icon: import it from `lucide` and add it to `ENTITY_ICON` or
 * `SELECTOR_ICON` below. Nothing else -- the atlas grows to fit.
 */

type LucideNode = readonly (readonly [string, Record<string, string | number>])[];

const ENTITY_ICON: Record<GraphNodeType, LucideNode> = {
  event: CalendarDays as LucideNode,
  person: User as LucideNode,
  organization: Building2 as LucideNode,
  product: Package as LucideNode,
  location: MapPin as LucideNode,
  selector: Fingerprint as LucideNode,
  group: UsersRound as LucideNode,
  vehicle: CarFront as LucideNode,
};

const SELECTOR_ICON: Record<SelectorType, LucideNode> = {
  phone: Phone as LucideNode,
  email: Mail as LucideNode,
  ip: Network as LucideNode,
  iban: Landmark as LucideNode,
  bankCard: CreditCard as LucideNode,
  passport: IdCard as LucideNode,
  nationalId: IdCard as LucideNode,
  imei: Smartphone as LucideNode,
  imsi: Smartphone as LucideNode,
  macAddress: Wifi as LucideNode,
  socialHandle: AtSign as LucideNode,
  cryptoAddress: Bitcoin as LucideNode,
  licensePlate: Car as LucideNode,
  drivingLicence: IdCard as LucideNode,
  domain: Globe as LucideNode,
};

/**
 * Best-effort selector kind from its display name (the normalized value). The
 * graph endpoint's nodes are bare `EntitySummary` with no `selectorType`, so a
 * phone reads as a phone / an email as an envelope without a round-trip. Returns
 * null when nothing matches -> the generic fingerprint.
 */
export function guessSelectorType(displayName: string): SelectorType | null {
  const v = displayName.trim();
  if (/^@[\w.]{2,}$/.test(v)) return "socialHandle";
  if (/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v)) return "email";
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(v)) return "ip";
  if (/^[0-9a-f]{1,4}(:[0-9a-f]{0,4}){2,7}$/i.test(v)) return "ip";
  if (/^(0x[a-fA-F0-9]{40}|bc1[a-z0-9]{20,80}|[13][a-km-zA-HJ-NP-Z1-9]{25,34}|4[0-9AB][0-9A-Za-z]{93})$/.test(v))
    return "cryptoAddress";
  if (/^[A-Z]{2}\d{2}[A-Z0-9]{8,30}$/i.test(v)) return "iban";
  if (/^\d{15}$/.test(v)) return "imei";
  const digits = v.replace(/[\s().+-]/g, "");
  if (/^\+?[\d\s().-]{6,18}$/.test(v) && digits.length >= 7 && digits.length <= 15) return "phone";
  return null;
}

const ICONS: readonly LucideNode[] = [...new Set([...Object.values(ENTITY_ICON), ...Object.values(SELECTOR_ICON)])];
const INDEX = new Map<LucideNode, number>(ICONS.map((icon, i) => [icon, i]));

/** Atlas slot of an entity node's icon (selectors use their kind when known). */
export function nodeIconIndex(entityType: GraphNodeType, selectorType?: SelectorType | null): number {
  const icon = entityType === "selector" && selectorType ? SELECTOR_ICON[selectorType] : ENTITY_ICON[entityType];
  return INDEX.get(icon) ?? -1;
}

/** Pixel size of one atlas cell; the icon fills {@link ICON_SCALE} of it. */
const CELL = 256;
/** Icon width as a share of the node disc (matches the old 56/100 badge). */
const ICON_SCALE = 0.56;

export type IconAtlas = { canvas: HTMLCanvasElement; columns: number; rows: number };

let atlas: IconAtlas | null = null;

function shapePath(tag: string, a: Record<string, string | number>): Path2D {
  const n = (k: string) => Number(a[k] ?? 0);
  const path = new Path2D();
  switch (tag) {
    case "path":
      return new Path2D(String(a.d));
    case "circle":
      path.arc(n("cx"), n("cy"), n("r"), 0, 2 * Math.PI);
      return path;
    case "ellipse":
      path.ellipse(n("cx"), n("cy"), n("rx"), n("ry"), 0, 0, 2 * Math.PI);
      return path;
    case "rect":
      path.roundRect(n("x"), n("y"), n("width"), n("height"), n("rx") || n("ry"));
      return path;
    case "line":
      path.moveTo(n("x1"), n("y1"));
      path.lineTo(n("x2"), n("y2"));
      return path;
    case "polyline":
    case "polygon": {
      const pts = String(a.points)
        .trim()
        .split(/[\s,]+/)
        .map(Number);
      for (let i = 0; i < pts.length; i += 2) path[i ? "lineTo" : "moveTo"](pts[i], pts[i + 1]);
      if (tag === "polygon") path.closePath();
      return path;
    }
    default:
      throw new Error(`node-glyphs: unsupported lucide element <${tag}>`);
  }
}

/**
 * The shared icon atlas, built on first use. White strokes over a dark halo so
 * each glyph reads on any disc colour and in either theme.
 */
export function getIconAtlas(): IconAtlas {
  if (atlas) return atlas;
  // power-of-two sides so WebGL1 can mipmap it
  const columns = 2 ** Math.ceil(Math.log2(Math.ceil(Math.sqrt(ICONS.length))));
  const rows = 2 ** Math.ceil(Math.log2(Math.ceil(ICONS.length / columns)));
  const canvas = document.createElement("canvas");
  canvas.width = columns * CELL;
  canvas.height = rows * CELL;
  const ctx = canvas.getContext("2d")!;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const scale = (CELL * ICON_SCALE) / 24;
  ICONS.forEach((icon, i) => {
    const paths = icon.map(([tag, attrs]) => shapePath(tag, attrs));
    ctx.setTransform(
      scale,
      0,
      0,
      scale,
      (i % columns) * CELL + (CELL - 24 * scale) / 2,
      Math.floor(i / columns) * CELL + (CELL - 24 * scale) / 2
    );
    for (const [stroke, width] of [
      ["#0b0b0f", 3.4],
      ["#ffffff", 2],
    ] as const) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = width;
      paths.forEach((p) => ctx.stroke(p));
    }
  });
  atlas = { canvas, columns, rows };
  return atlas;
}
