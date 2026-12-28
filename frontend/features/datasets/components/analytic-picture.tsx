import { cn } from "@/lib/utils";

/**
 * A small drawing of what each analytic does. The user's files are drawn in neutral tones, and whatever Cipher finds in
 * them in amber, the app's colour for AI results. Every name and number is made up (the passport is the ICAO specimen).
 */

const INK = "var(--muted-foreground)";
const FOUND = "var(--annotation)";
const PAPER = "var(--card)";
const ON_FOUND = "var(--annotation-foreground)";
const SIZE = 10;

const widthOf = (text: string, size = SIZE) => text.length * size * 0.56;

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A sheet, card or window of the user's own. */
function Sheet({ x, y, w, h, r = 5 }: Box & { r?: number }) {
  return <rect x={x} y={y} width={w} height={h} rx={r} fill={PAPER} stroke={INK} strokeOpacity={0.45} />;
}

/** Something Cipher found, or made from what it found. */
function Found({ x, y, w, h, r = 5, isDashed = false }: Box & { r?: number; isDashed?: boolean }) {
  return (
    <rect
      x={x}
      y={y}
      width={w}
      height={h}
      rx={r}
      fill={FOUND}
      fillOpacity={0.1}
      stroke={FOUND}
      strokeWidth={1.25}
      strokeDasharray={isDashed ? "4 3" : undefined}
    />
  );
}

/** Lines of writing too small to read. */
function Lines({ x, y, widths, gap = 9 }: { x: number; y: number; widths: number[]; gap?: number }) {
  return widths.map((width, index) => (
    <rect
      key={`${index}-${width}`}
      x={x}
      y={y + index * gap}
      width={width}
      height={3}
      rx={1.5}
      fill={INK}
      fillOpacity={0.35}
    />
  ));
}

function Words({
  x,
  y,
  children,
  size = SIZE,
  tone = "foreground",
  anchor = "start",
  isBold = false,
}: {
  x: number;
  y: number;
  children: string;
  size?: number;
  tone?: "foreground" | "muted";
  anchor?: "start" | "middle" | "end";
  isBold?: boolean;
}) {
  return (
    <text
      x={x}
      y={y}
      fontSize={size}
      fill={tone === "muted" ? INK : "var(--foreground)"}
      textAnchor={anchor}
      fontWeight={isBold ? 600 : 400}
    >
      {children}
    </text>
  );
}

/** A label Cipher puts on something, centred on `x`. */
function Tag({ x, y, children }: { x: number; y: number; children: string }) {
  const w = widthOf(children, 9) + 12;
  return (
    <g>
      <rect x={x - w / 2} y={y} width={w} height={15} rx={7.5} fill={FOUND} />
      <text x={x} y={y + 10.5} fontSize={9} fontWeight={600} textAnchor="middle" fill={ON_FOUND}>
        {children}
      </text>
    </g>
  );
}

function Arrow({ x = 160, y = 90 }: { x?: number; y?: number }) {
  return (
    <path
      d={`M${x - 11} ${y}h20m-6 -5l6 5l-6 5`}
      fill="none"
      stroke={INK}
      strokeOpacity={0.7}
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  );
}

/** A dashed line between two things that may belong together. */
const Link = ({ d }: { d: string }) => (
  <path d={d} fill="none" stroke={FOUND} strokeWidth={1.5} strokeDasharray="4 3" strokeLinecap="round" />
);

/** Head and shoulders, `size` wide, standing on `y`. */
function Person({ x, y, size = 40, shade = 0.4 }: { x: number; y: number; size?: number; shade?: number }) {
  const r = size * 0.23;
  return (
    <g fill={INK} fillOpacity={shade}>
      <circle cx={x} cy={y - size * 0.72} r={r} />
      <path d={`M${x - size / 2} ${y}a${size / 2} ${size * 0.42} 0 0 1 ${size} 0z`} />
    </g>
  );
}

/** A photo of hills under a sun. */
function Landscape({ x, y, w, h }: Box) {
  return (
    <g>
      <Sheet x={x} y={y} w={w} h={h} r={4} />
      <circle cx={x + w * 0.74} cy={y + h * 0.3} r={h * 0.1} fill={INK} fillOpacity={0.45} />
      <path
        d={`M${x + 1} ${y + h * 0.8}l${w * 0.3} ${-h * 0.42}l${w * 0.22} ${h * 0.26}l${w * 0.14} ${-h * 0.14}l${w * 0.34 - 2} ${h * 0.3}v${h * 0.2 - 5}a4 4 0 0 1 -4 4h${-(w - 10)}a4 4 0 0 1 -4 -4z`}
        fill={INK}
        fillOpacity={0.3}
      />
    </g>
  );
}

function Boat({ x, y, w, h }: Box) {
  const cx = x + w / 2;
  const sea = y + h * 0.72;
  return (
    <g>
      <Sheet x={x} y={y} w={w} h={h} r={4} />
      <path d={`M${x + w * 0.58} ${sea}a${h * 0.14} ${h * 0.14} 0 0 1 ${h * 0.28} 0z`} fill={INK} fillOpacity={0.3} />
      <path d={`M${x + 1} ${sea}h${w - 2}`} stroke={INK} strokeOpacity={0.5} />
      <path
        d={`M${cx - 13} ${sea - 5}h24l-5 8h-14zM${cx - 3} ${sea - 8}v-20l12 20zM${cx - 6} ${sea - 8}v-14l-7 14z`}
        fill={INK}
        fillOpacity={0.75}
      />
    </g>
  );
}

function Crest({ x, y, size }: { x: number; y: number; size: number }) {
  const s = size / 24;
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`} stroke={INK} strokeLinejoin="round">
      <path d="M12 1l9 3v8c0 6-4 9.500-9 11c-5-1.500-9-5-9-11V4z" fill={PAPER} strokeWidth={1.4} />
      <path d="M6 11l6-4l6 4M6 15.500l6-4l6 4" fill="none" strokeWidth={1.6} strokeOpacity={0.7} />
    </g>
  );
}

function SearchBox({ children }: { children: string }) {
  return (
    <g>
      <Sheet x={50} y={20} w={220} h={26} r={13} />
      <g fill="none" stroke={INK} strokeWidth={1.4} strokeLinecap="round">
        <circle cx={66} cy={32} r={4} />
        <path d="M69 35l3.500 3.500" />
      </g>
      <Words x={80} y={36.5}>
        {children}
      </Words>
    </g>
  );
}

/** A card of what was read, line by line. */
function Fields({ x, y, w, rows }: { x: number; y: number; w: number; rows: [string, string][] }) {
  return (
    <g>
      <Found x={x} y={y} w={w} h={rows.length * 25 + 10} />
      {rows.map(([label, value], index) => (
        <g key={label}>
          <Words x={x + 10} y={y + 15 + index * 25} size={8} tone="muted">
            {label}
          </Words>
          <Words x={x + 10} y={y + 26 + index * 25}>
            {value}
          </Words>
        </g>
      ))}
    </g>
  );
}

const PICTURES: Record<string, React.ReactNode> = {
  staging: (
    <>
      {[2, 1, 0].map((index) => (
        <g key={index}>
          <Sheet x={48 + index * 13} y={62 - index * 13} w={62} h={80} />
        </g>
      ))}
      <Lines x={58} y={78} widths={[42, 36, 42, 28, 38, 20]} />
      <Arrow x={162} />
      {["PDF", "Email", "Photo", "Table"].map((name, index) => {
        const [x, y] = [196 + (index % 2) * 52, 24 + Math.floor(index / 2) * 70];
        return (
          <g key={name}>
            <Sheet x={x} y={y} w={44} h={62} />
            <Lines x={x + 9} y={y + 11} widths={[26, 20, 26]} gap={7} />
            <Tag x={x + 22} y={y + 40}>
              {name}
            </Tag>
          </g>
        );
      })}
    </>
  ),
  archiveExtraction: (
    <>
      <Sheet x={46} y={48} w={78} h={84} />
      <path d="M85 48v44" stroke={INK} strokeOpacity={0.7} strokeWidth={3} strokeDasharray="4 4" />
      <rect x={78} y={92} width={14} height={18} rx={3} fill={PAPER} stroke={INK} strokeOpacity={0.7} />
      <Words x={85} y={124} size={9} tone="muted" anchor="middle">
        photos.zip
      </Words>
      <Arrow />
      {[0, 1, 2].map((index) => (
        <g key={index}>
          <Found x={196 + index * 14} y={36 + index * 20} w={62} h={68} />
          <Lines x={206 + index * 14} y={50 + index * 20} widths={index === 2 ? [40, 34, 42, 26] : [40]} />
        </g>
      ))}
    </>
  ),
  textExtraction: (
    <>
      <Sheet x={44} y={34} w={70} h={92} />
      <Lines x={54} y={62} widths={[50, 44, 50, 38, 46, 28]} />
      <rect x={54} y={44} width={24} height={11} rx={2.5} fill={INK} fillOpacity={0.6} />
      <Words x={66} y={52.5} size={8} anchor="middle" isBold>
        PDF
      </Words>
      <Sheet x={72} y={104} w={62} h={42} />
      <path d="M73 107l30 21l30 -21" fill="none" stroke={INK} strokeOpacity={0.6} />
      <Arrow x={164} />
      <Found x={190} y={42} w={94} h={96} />
      <Words x={200} y={62}>
        Please find the
      </Words>
      <Words x={200} y={78}>
        signed copy of
      </Words>
      <Words x={200} y={94}>
        the agreement
      </Words>
      <Words x={200} y={110}>
        attached. The
      </Words>
      <Words x={200} y={126}>
        first payment…
      </Words>
    </>
  ),
  ocr: (
    <>
      <g transform="rotate(-4 88 90)">
        <Sheet x={46} y={30} w={86} h={118} />
        <g fill="none" stroke={INK} strokeOpacity={0.75} strokeWidth={1.4} strokeLinecap="round">
          <path d="M58 48c4-6 6 5 10 0s6 4 10-1s6 5 11 0s7 3 10 0" />
          <path d="M58 66c3-5 6 4 9 0s7 4 11-1s5 4 9 0" />
          <path d="M58 84c5-6 6 5 11 0s6 4 10-1s7 5 11 0s6 3 9 0s6 3 9 0" strokeOpacity={0.45} />
          <path d="M58 102c4-5 6 4 9 0s6 3 9 0s7 4 11-1s6 3 9 0" strokeOpacity={0.45} />
          <path d="M80 132c8-14 10 8 16-3s8 6 18-2" strokeOpacity={0.45} />
        </g>
      </g>
      <rect x={34} y={72} width={112} height={16} fill={FOUND} fillOpacity={0.12} />
      <path d="M34 88h112" stroke={FOUND} strokeWidth={1.75} strokeLinecap="round" />
      <Arrow x={170} />
      <Found x={194} y={46} w={102} h={88} />
      <Words x={204} y={66} isBold>
        Delivery note
      </Words>
      <Words x={204} y={83}>
        14 March
      </Words>
      <Words x={204} y={100}>
        3 crates, glass
      </Words>
      <Words x={204} y={117}>
        Signed on arrival
      </Words>
    </>
  ),
  textEmbedding: (
    <>
      <SearchBox>weekend away</SearchBox>
      <Found x={50} y={60} w={220} h={34} />
      <Words x={62} y={74} size={9}>
        The ferry leaves on Saturday at nine,
      </Words>
      <Words x={62} y={86} size={9}>
        and the cabin is ours until Monday.
      </Words>
      <Sheet x={50} y={102} w={220} h={24} />
      <Lines x={62} y={109} widths={[170, 120]} gap={7} />
      <Sheet x={50} y={134} w={220} h={24} />
      <Lines x={62} y={141} widths={[150, 186]} gap={7} />
    </>
  ),
  tableExtraction: (
    <>
      <Sheet x={42} y={56} w={236} h={92} />
      <rect x={42.5} y={56.5} width={235} height={20} rx={5} fill={INK} fillOpacity={0.14} />
      {[121, 200].map((x) => (
        <path key={x} d={`M${x} 56v92`} stroke={INK} strokeOpacity={0.3} />
      ))}
      {[76, 100, 124].map((y) => (
        <path key={y} d={`M42 ${y}h236`} stroke={INK} strokeOpacity={0.3} />
      ))}
      {["fld_01", "fld_02", "fld_03"].map((name, index) => (
        <Words key={name} x={52 + index * 79} y={70} size={9} tone="muted">
          {name}
        </Words>
      ))}
      {[
        ["G. Wexley", "555-0142", "Lisbon"],
        ["M. Odell", "555-0187", "Tromsø"],
        ["R. Vantz", "555-0119", "Lisbon"],
      ].map((cells, row) =>
        cells.map((cell, column) => (
          <Words key={`${row}-${cell}-${column}`} x={52 + column * 79} y={92 + row * 24}>
            {cell}
          </Words>
        ))
      )}
      <Tag x={81} y={34}>
        Name
      </Tag>
      <Tag x={160} y={34}>
        Phone
      </Tag>
      <Tag x={239} y={34}>
        City
      </Tag>
    </>
  ),
  languageDetection: (
    <>
      {[
        ["Nos vemos mañana a las ocho", "Spanish"],
        ["До встречи на вокзале", "Russian"],
        ["On se retrouve demain matin", "French"],
      ].map(([text, language], index) => (
        <g key={language}>
          <Sheet x={36} y={30 + index * 42} w={248} h={34} />
          <Words x={48} y={50.5 + index * 42}>
            {text}
          </Words>
          <Tag x={252} y={39.5 + index * 42}>
            {language}
          </Tag>
        </g>
      ))}
    </>
  ),
  translation: (
    <>
      <Sheet x={60} y={34} w={200} h={44} />
      <Words x={74} y={52} size={8} tone="muted">
        Spanish
      </Words>
      <Words x={74} y={66} size={11}>
        Nos vemos mañana a las ocho
      </Words>
      <path
        d="M160 84v12m-4 -4l4 4l4 -4"
        fill="none"
        stroke={INK}
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Found x={60} y={102} w={200} h={44} />
      <Words x={74} y={120} size={8} tone="muted">
        English
      </Words>
      <Words x={74} y={134} size={11}>
        See you tomorrow at eight
      </Words>
    </>
  ),
  textSummarization: (
    <>
      <Sheet x={56} y={28} w={76} h={100} />
      <Sheet x={48} y={36} w={76} h={100} />
      <Sheet x={40} y={44} w={76} h={100} />
      <Lines x={50} y={56} widths={[56, 50, 56, 42, 56, 52, 56, 46, 30]} />
      <Arrow x={158} />
      <Found x={184} y={56} w={112} h={68} />
      <Words x={195} y={76}>
        Warehouse lease,
      </Words>
      <Words x={195} y={92}>
        signed in May and
      </Words>
      <Words x={195} y={108}>
        ending in 2027.
      </Words>
    </>
  ),
  entityExtraction: (
    <>
      <Sheet x={30} y={42} w={260} h={96} />
      <Found x={42} y={58} w={76} h={19} r={4} />
      <Found x={146} y={58} w={75} h={19} r={4} />
      <Found x={56} y={101} w={46} h={19} r={4} />
      <Words x={46} y={71.5} size={11.5}>
        Greg Wexley
      </Words>
      <Words x={122} y={71.5} size={11.5}>
        met
      </Words>
      <Words x={150} y={71.5} size={11.5}>
        Norvane Ltd
      </Words>
      <Words x={226} y={71.5} size={11.5}>
        on Friday
      </Words>
      <Words x={42} y={114.5} size={11.5}>
        in
      </Words>
      <Words x={60} y={114.5} size={11.5}>
        Lisbon
      </Words>
      <Words x={107} y={114.5} size={11.5}>
        to sign the papers.
      </Words>
      <Words x={80} y={89} size={8.5} tone="muted" anchor="middle">
        Person
      </Words>
      <Words x={183} y={89} size={8.5} tone="muted" anchor="middle">
        Organization
      </Words>
      <Words x={79} y={131} size={8.5} tone="muted" anchor="middle">
        Place
      </Words>
    </>
  ),
  contactExtraction: (
    <>
      <Sheet x={36} y={52} w={100} h={76} />
      <rect x={46} y={62} width={34} height={42} rx={4} fill={INK} fillOpacity={0.12} />
      <Person x={63} y={104} size={30} />
      <Lines x={88} y={66} widths={[38, 30, 34]} />
      <Words x={86} y={121} size={8.5} tone="muted" anchor="middle">
        contacts.vcf
      </Words>
      <Arrow x={160} />
      <Fields
        x={180}
        y={47}
        w={126}
        rows={[
          ["Name", "Greg Wexley"],
          ["Email", "gwexley04@gmail.com"],
          ["Phone", "555-0142"],
        ]}
      />
    </>
  ),
  selectorExtraction: (
    <>
      <Sheet x={40} y={30} w={240} h={120} />
      <Found x={98} y={43} w={129} h={18} r={4} />
      <Found x={70} y={71} w={58} h={18} r={4} />
      <Found x={52} y={112} w={176} h={18} r={4} />
      <Words x={52} y={56} size={11}>
        Write to
      </Words>
      <Words x={102} y={56} size={11}>
        gwexley04@gmail.com
      </Words>
      <Words x={52} y={84} size={11}>
        or
      </Words>
      <Words x={74} y={84} size={11}>
        555-0142
      </Words>
      <Words x={134} y={84} size={11}>
        and pay the rest into
      </Words>
      <Words x={56} y={125} size={11}>
        DE89 3704 0044 0532 0130 00
      </Words>
      <Words x={232} y={55.5} size={8.5} tone="muted">
        Email
      </Words>
      <Words x={99} y={99} size={8.5} tone="muted" anchor="middle">
        Phone
      </Words>
      <Words x={52} y={142} size={8.5} tone="muted">
        Bank account
      </Words>
    </>
  ),
  signatureExtraction: (
    <>
      <Sheet x={40} y={24} w={136} h={132} />
      <Lines x={52} y={36} widths={[70, 108, 100, 84]} />
      <Found x={47} y={80} w={122} h={68} />
      <Words x={56} y={96} isBold>
        Greg Wexley
      </Words>
      <Words x={56} y={110}>
        Operations manager
      </Words>
      <Words x={56} y={124}>
        Norvane Ltd
      </Words>
      <Words x={56} y={138}>
        555-0142
      </Words>
      {["Name", "Title", "Employer", "Phone"].map((label, index) => (
        <g key={label}>
          <path d={`M169 ${92.5 + index * 14}h26`} stroke={FOUND} strokeOpacity={0.6} strokeDasharray="2 3" />
          <Words x={202} y={96 + index * 14} tone="muted">
            {label}
          </Words>
        </g>
      ))}
    </>
  ),
  relationshipExtraction: (
    <>
      <g stroke={FOUND} strokeLinecap="round">
        <path d="M84 60L170 88" strokeWidth={5} />
        <path d="M170 88L250 50" strokeWidth={2.5} />
        <path d="M170 88L238 134" strokeWidth={3.5} />
        <path d="M170 88L92 136" strokeWidth={1.25} />
        <path d="M84 60L92 136" strokeWidth={1.25} />
      </g>
      {(
        [
          [84, 60, 40],
          [250, 50, 34],
          [238, 134, 36],
          [92, 136, 32],
          [170, 88, 48],
        ] as const
      ).map(([x, y, size]) => (
        <g key={`${x}-${y}`}>
          <circle cx={x} cy={y} r={size / 2} fill={PAPER} stroke={INK} strokeOpacity={0.6} />
          <Person x={x} y={y + size * 0.32} size={size * 0.62} shade={0.55} />
        </g>
      ))}
      <g transform="translate(118 62)">
        <rect width={20} height={14} rx={2} fill={PAPER} stroke={FOUND} />
        <path d="M1 2l9 6l9 -6" fill="none" stroke={FOUND} />
      </g>
    </>
  ),
  eventExtraction: (
    <>
      <Sheet x={34} y={42} w={112} h={96} />
      <Lines x={46} y={56} widths={[50, 86]} />
      <Words x={46} y={90}>
        Lunch on the 14th
      </Words>
      <Words x={46} y={104}>
        at noon, as before
      </Words>
      <Lines x={46} y={116} widths={[74, 40]} />
      <Arrow x={171} />
      <Found x={196} y={36} w={90} h={108} r={8} />
      <path d="M196 44a8 8 0 0 1 8 -8h74a8 8 0 0 1 8 8v14h-90z" fill={FOUND} />
      <text x={241} y={51.5} fontSize={9.5} fontWeight={700} textAnchor="middle" fill={ON_FOUND}>
        MARCH
      </text>
      <Words x={241} y={98} size={32} anchor="middle" isBold>
        14
      </Words>
      <Words x={241} y={116} anchor="middle">
        12:00
      </Words>
      <Words x={241} y={131} anchor="middle" tone="muted">
        Lunch
      </Words>
    </>
  ),
  imageExtraction: (
    <>
      <Sheet x={42} y={26} w={96} h={128} />
      <Lines x={54} y={38} widths={[72, 60]} />
      <Landscape x={54} y={60} w={72} h={48} />
      <Lines x={54} y={118} widths={[72, 66, 40]} />
      <g stroke={FOUND} strokeDasharray="3 3" strokeOpacity={0.8}>
        <path d="M126 62L176 42M126 106L176 138" />
      </g>
      <Landscape x={176} y={42} w={112} h={96} />
      <Found x={176} y={42} w={112} h={96} r={4} />
    </>
  ),
  imageEmbedding: (
    <>
      <SearchBox>a boat at sunset</SearchBox>
      <Landscape x={42} y={68} w={70} h={78} />
      <g>
        <Sheet x={208} y={68} w={70} h={78} r={4} />
        <path d="M224 132v-28l19 -16l19 16v28z" fill={INK} fillOpacity={0.35} />
        <rect x={238} y={114} width={10} height={18} fill={PAPER} />
      </g>
      <Boat x={122} y={62} w={76} h={90} />
      <Found x={122} y={62} w={76} h={90} r={4} />
    </>
  ),
  exifLocation: (
    <>
      <Landscape x={34} y={54} w={92} h={72} />
      <Arrow x={150} />
      <g>
        <Sheet x={176} y={34} w={114} h={112} r={8} />
        <g fill="none" stroke={INK} strokeOpacity={0.35} strokeWidth={3}>
          <path d="M177 74C210 66 236 96 289 82" />
          <path d="M214 35C206 70 232 104 222 145" />
          <path d="M256 35C262 74 250 110 264 145" strokeWidth={1.5} />
          <path d="M177 118C214 124 246 112 289 124" strokeWidth={1.5} />
        </g>
        <circle cx={233} cy={101} r={13} fill={FOUND} fillOpacity={0.18} />
        <path d="M233 102c-9 -11 -13 -17 -13 -24a13 13 0 0 1 26 0c0 7 -4 13 -13 24z" fill={FOUND} />
        <circle cx={233} cy={78} r={4.5} fill="var(--background)" />
      </g>
    </>
  ),
  faceDetection: (
    <>
      <Sheet x={48} y={26} w={224} h={128} r={6} />
      <Person x={104} y={153} size={76} shade={0.35} />
      <Person x={166} y={153} size={92} shade={0.5} />
      <Person x={224} y={153} size={70} shade={0.35} />
      <Found x={83} y={77} w={42} h={42} r={4} />
      <Found x={140} y={61} w={52} h={52} r={4} />
      <Found x={205} y={83} w={38} h={38} r={4} />
    </>
  ),
  faceMatching: (
    <>
      <Sheet x={30} y={42} w={88} h={96} r={6} />
      <Person x={74} y={137} size={74} shade={0.45} />
      <Found x={52} y={61} w={44} h={44} r={4} />
      <Link d="M96 83H202" />
      <Tag x={160} y={61}>
        Same person?
      </Tag>
      <Sheet x={202} y={42} w={88} h={96} r={6} />
      <circle cx={246} cy={80} r={23} fill={INK} fillOpacity={0.12} />
      <Person x={246} y={99} size={36} shade={0.6} />
      <Words x={246} y={121} anchor="middle" isBold>
        Greg Wexley
      </Words>
    </>
  ),
  faceClustering: (
    <>
      <Found x={34} y={40} w={116} h={84} r={16} isDashed />
      <Found x={174} y={40} w={76} h={84} r={16} isDashed />
      {(
        [
          [62, 66, 0.6],
          [92, 66, 0.6],
          [122, 66, 0.6],
          [77, 98, 0.6],
          [107, 98, 0.6],
          [199, 66, 0.35],
          [227, 66, 0.35],
          [213, 98, 0.35],
          [276, 82, 0.2],
        ] as const
      ).map(([x, y, shade]) => (
        <g key={`${x}-${y}`}>
          <circle cx={x} cy={y} r={12.5} fill={PAPER} stroke={INK} strokeOpacity={0.5} />
          <Person x={x} y={y + 8} size={16} shade={shade} />
        </g>
      ))}
      <Words x={92} y={142} anchor="middle" tone="muted">
        Person 1
      </Words>
      <Words x={212} y={142} anchor="middle" tone="muted">
        Person 2
      </Words>
    </>
  ),
  plateDetection: (
    <>
      <Sheet x={56} y={22} w={208} h={136} r={6} />
      <g stroke={INK} strokeOpacity={0.6} strokeLinejoin="round">
        <path d="M112 78l12 -34a6 6 0 0 1 6 -4h60a6 6 0 0 1 6 4l12 34z" fill={INK} fillOpacity={0.12} />
        <path d="M96 84a8 8 0 0 1 8 -8h112a8 8 0 0 1 8 8v36a6 6 0 0 1 -6 6h-116a6 6 0 0 1 -6 -6z" fill={PAPER} />
        <path
          d="M106 126v10a4 4 0 0 0 4 4h12a4 4 0 0 0 4 -4v-10M194 126v10a4 4 0 0 0 4 4h12a4 4 0 0 0 4 -4v-10"
          fill="none"
        />
      </g>
      <rect x={102} y={86} width={20} height={9} rx={3} fill={INK} fillOpacity={0.5} />
      <rect x={198} y={86} width={20} height={9} rx={3} fill={INK} fillOpacity={0.5} />
      <Found x={127} y={97} w={66} h={21} r={3} />
      <Words x={160} y={112} size={11.5} anchor="middle" isBold>
        7KLM 204
      </Words>
    </>
  ),
  identityDocument: (
    <>
      <Sheet x={26} y={40} w={134} h={100} r={6} />
      <Words x={36} y={54} size={7.5} tone="muted">
        PASSPORT · UTOPIA
      </Words>
      <rect x={36} y={61} width={34} height={42} rx={3} fill={INK} fillOpacity={0.12} />
      <Person x={53} y={103} size={30} />
      <Lines x={78} y={64} widths={[46, 60, 40, 54, 34]} />
      <g fontFamily="var(--font-mono), monospace">
        <Words x={36} y={120} size={5.6} tone="muted">
          {"P<UTOERIKSSON<<ANNA<MARIA<<<<<<<"}
        </Words>
        <Words x={36} y={130} size={5.6} tone="muted">
          {"L898902C36UTO7408122F1204159ZE18"}
        </Words>
      </g>
      <Arrow x={179} />
      <Fields
        x={200}
        y={47}
        w={98}
        rows={[
          ["Name", "Anna Eriksson"],
          ["Passport", "L898902C3"],
          ["Born", "12 Aug 1974"],
        ]}
      />
    </>
  ),
  emblemDetection: (
    <>
      <Sheet x={46} y={24} w={100} h={132} />
      <Crest x={58} y={36} size={26} />
      <Found x={54} y={32} w={34} h={34} r={4} />
      <Lines x={58} y={80} widths={[76, 70, 76, 58, 76, 40]} />
      <g stroke={FOUND} strokeDasharray="3 3" strokeOpacity={0.8}>
        <path d="M88 34L184 46M88 64L184 134" />
      </g>
      <Found x={184} y={46} w={88} h={88} r={8} />
      <Crest x={199} y={60} size={58} />
    </>
  ),
  emblemMatching: (
    <>
      <Sheet x={40} y={50} w={80} h={80} r={8} />
      <Crest x={54} y={63} size={52} />
      <Link d="M120 90H188" />
      <Sheet x={188} y={50} w={98} h={80} r={8} />
      <g fill="none" stroke={FOUND} strokeWidth={1.6} strokeLinejoin="round">
        <path d="M224 94v-26h16v26M240 78h10v16M216 94h42" />
        <path d="M229 74h6M229 81h6M229 88h6" strokeLinecap="round" />
      </g>
      <Words x={237} y={114} anchor="middle" isBold>
        Norvane Ltd
      </Words>
    </>
  ),
};

/** What an analytic does, as a picture; nothing for one without a drawing. */
export function AnalyticPicture({ type, className }: { type: string; className?: string }) {
  const picture = PICTURES[type];
  if (!picture) return null;
  return (
    <div className={cn("bg-background", className)}>
      <svg viewBox="0 0 320 180" aria-hidden className="block h-auto w-full select-none">
        {picture}
      </svg>
    </div>
  );
}
