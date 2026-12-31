# nerd labeling guide

One guide for every label `nerd` learns, used by analysts reviewing a gold text and as the
instructions of the local LLM that labels training text. Examples are made up.

Label what the text **names**, the way it is written there. A span is the exact characters of
the name: never fix spelling, casing or spacing, never add what the text leaves out.

## Labels

| label | what | not this |
|---|---|---|
| `person.name` | a person's name, nickname, username-like name used as a name (`Greg`, `G. Wexley`, `WEXLEY, GREG`, `gwexley` signing an email) | titles and roles alone (`the Director`, `Coach`), email addresses, @handles |
| `organization.name` | a company, agency, school, team, club, band, publication; a company's own name is an organization everywhere, also as the service (`Medium`, `Acme Corp.`, `The New York Times`, `your Quillpay account`, `pay with Quillpay`) | a named offering of a company (`product.name`), generic groups (`the board`), bare web addresses (`acme.com`, but `Acme.com` used as the brand's name counts) |
| `product.name` | a named product, app, service or software offering that is not just the company's name (`Quillpay Debit Card`, `Acme Cloud`, `iPhone`, `React`, `PyTorch`) | the company alone (`Quillpay`, `Acme`), programming languages, protocols and file formats (`Python`, `GraphQL`, `JSON`), menu items (`My Account`) |
| `location.name` | a named place: country, region, state, city, neighbourhood, landmark, building, room, venue, airport, road, river, mountain (`France`, `CA` in a list of states, `Lonely Mountain`, `JFK`, `I-95 North`, `East Tower Community Room`) | an address or part of one (see below), adjectives (`French`, `UK-based`) |
| `location.address` | a postal or street address, PO box or private mailbox, as one span | a bare city or country with no street, box or postcode |

## Boundaries

- **Leave out** honorifics and roles (`Dr.`, `Mr`, `Coach`, `CEO`), possessive `'s` / `’s`,
  quotes, brackets and other punctuation around a name: `(Greg Wexley)` → `Greg Wexley`;
  `Wexley’s` → `Wexley`.
- **Keep** what belongs to the name: middle names and initials (`Greg T. Wexley`), suffixes
  (`Jr.`, `III`), particles (`van der`, `al-`, `bin`), hyphens and apostrophes inside a name
  (`O'Wexley`, `Wexley-Marsh`), the legal form of an organization (`Acme, Inc.`, `Wexley LLC`),
  a leading `The` that is part of the name (`The New York Times`), but not `the` in running
  text (`the White House` → `White House`).
- **One span per name.** `Greg and Zoe Wexley` is two people: `Greg`, `Zoe Wexley`. Names
  separated by a comma, slash, `|` or line break are separate spans (`Greg Wexley/Zoe Wexley`).
- `Last, First` is one person and one span, comma included: `From: Wexley, Greg T.` → `Wexley, Greg T.`.
- A date is never a name: leave `Sep 24` and `July 2000` unlabeled.
- A name never runs across a line break; an address may. Leave half a name cut by a line break unlabeled when it is
  an ordinary word (`Fennowick` / `Energy` → only `Fennowick`).
- A name in a headline counts like anywhere else: `PyTorch Models With Less Code` → `PyTorch`.
- `Name for The New York Times` (photo credit): `Name` is a person, `The New York Times` an
  organization.
- Nested names: label the outer one only. `Wexley Foundation` is an organization (no person
  span inside it); `University of Delaware` is an organization; `Gulf of Mexico` is a place.

## Addresses

An address is **one span from its first to its last part**: house number or building name,
street, unit/suite/floor/PMB/PO box, city, state or province, postcode, and a country written
right after them. Separators inside it stay inside it (`,` `·` `|` line breaks).

- `418 Larkmoor St, PMB 30517, Thistlebury, CA 94199` -- one span, starting at `418`.
- `720 Quillfield Street #310, Fennowick, CA 94077 USA` -- one span, `USA` included.
- `P.O. Box 913, Thistlebury, CA 94199-0913` -- one span.
- `One Larkmoor Plaza, Fennowick, VA 22999` -- one span, a spelled-out house number included.
- `Wexley Towers 4100 Larkmoor Drive, Fennowick, VA 22999` -- starts at `Wexley Towers` when a
  building name leads the address.
- Stop before anything that isn't the address: `Tel`, a phone number, `Unsubscribe`, `View`,
  `Privacy Policy`, `©2026`, a company name before it (`Acme Inc. · 12 Elm St …` -- the company is
  its own `organization.name`).
- Inside an address, the city, state and country are **not** separate `location.name` spans.
- A city and state with no street: with a postcode (`Fennowick VA 22999`) it is an address;
  without one it is a `location.name` per place (`Fennowick, VA` → `Fennowick`, `VA`).
- Directions (`Larkmoor Street between 3rd and 4th`) and a street named in running text
  (`on Quillfield Drive`) are `location.name`, not addresses.

## Not entities

Headings and calls to action in capitals (`HURRY`, `Watch Now`, `More for You`), months and
days, hashtags, URLs, email addresses, phone numbers, IDs. When unsure whether
a capitalized word is a name, ask: could it be looked up as that person, organization or
place? If not, leave it unlabeled.
