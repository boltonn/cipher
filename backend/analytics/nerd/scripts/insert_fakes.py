"""Training texts for nerd from public Enron emails, every person, organization, place, product and address known.

A local LLM rewrites each email with a cast of fakes (Faker names from many locales, a public brand and a fake
company, a place, a street address, often a real product of the brand): every original name is replaced by a cast
member and one extra is added (an email signature, an Outlook reply header, a "Surname, Given" list, a ship-to form,
an order line for the product, ...). Each cast mention is wrapped in a tag (`<per>`, `<org>`, `<loc>`, `<adr>`,
`<pro>`), so the spans are exact. A rewrite is kept only if every
tag holds a cast member, no cast name appears untagged, and nerd finds no other entity outside the tags.
Rows go to `--out` (resumable) for `synth.py bio --corpus enronfake --lang eng`.

Local models only (``LLM__BASE_URL`` / ``LLM__MODEL`` / ``VLLM_API_KEY`` from the backend ``.env``)::

    uv run --no-sync --offline --with faker python analytics/nerd/scripts/insert_fakes.py \
        ~/data/enron --out ~/data/ner/enron/inserted.jsonl --n 4000 --brands ~/data/ner/enron/brands.json \
        --products ~/data/ner/enron/products.json
"""

import argparse
import asyncio
import email
import hashlib
import json
import os
import random
import re
from email import policy
from functools import cache
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger
from nerd.data.pii_swap import ADDRESS, ORG, PERSON, PLACE, PRODUCT
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, Field
from tqdm.asyncio import tqdm

from cipher.utils.models import ModelFile, model_path

LOCALES = ["en_US", "en_US", "en_US", "en_GB", "en_IN", "es_MX", "fr_FR", "de_DE", "it_IT", "pt_BR", "nl_NL"]
LOCALES += ["pl_PL", "tr_TR", "vi_VN", "en_PH", "ga_IE", "yo_NG", "zu_ZA"]
LABEL_OF = {"per": PERSON, "org": ORG, "loc": PLACE, "adr": ADDRESS, "pro": PRODUCT}
_MARKER = re.compile(r"<(/?)(per|org|loc|adr|pro)>")
_BRACKETED = re.compile(r"<(?![^>\n]*[@:])[^>\n]{1,80}>")
_JOIN = re.compile(r" {1,3}|, ?|\. ?")
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_EDRM_FOOTER = re.compile(r"\n*\*{5,}\s*EDRM Enron Email Data Set.*?\*{5,}\s*", re.S)
# the routing after a name in a Lotus Notes address (`Greg Wexley/HOU/ECT@ECT`): codes, never an entity
_NOTES_ROUTE = re.compile(r"[/\\][A-Z][\w&.-]*(?: [A-Z][\w&.-]*)*(?:[/\\][\w&.-]+(?: [A-Z][\w&.-]*)*)*(?:@[\w.-]+)?")
_TITLES = re.compile(r"^(?:mr|mrs|ms|miss|dr|prof|mx)\.?\s+", re.I)
EXTRAS = [
    "End the email with a signature block for {sender}, one item per line: full name, a job title, {company}, "
    'the street address over two lines, then "Phone: 555-01xx" and "Fax: 555-01xx" lines.',
    'Start the email with a forwarded Lotus Notes header: a "--------- Forwarded by Given Surname/HOU/ECT on '
    '05/14/2001 09:12 AM ---------" line, then "To: Given Surname/HOU/ECT@ECT, Given Surname/Corp/Enron@ENRON" '
    'and "cc:" lines naming the people. Keep the routing after each name (/HOU/ECT@ECT) as written and untagged.',
    'Start the email with an Outlook reply header ("From: Surname, Given  Sent: ...  To: ...  Cc: ...  Subject: '
    '...") that names two of the people as "Surname, Given".',
    'Start the email with a quoted reply line such as "On <date>, <full name> wrote:" for one of the people.',
    'Add a short list of attendees or recipients, one per line, written as "Surname, Given" or with initials.',
    "Add a shipping or billing form with labelled fields (Name:, Company:, Street Address:, City:, State:, Zip:) "
    "filled in from the cast. Tag only the filled-in values.",
    "Mention {brand} twice: once in a sentence about an order, delivery, payment or support case, once as "
    '"{brand} Support" or "{brand} Customer Care".',
    "Greet one person by given name only and sign off with the sender's given name only.",
    "Mention one person in all capitals, as in a form or header, and another with a middle initial.",
]
PRODUCT_EXTRAS = [
    "Add an order confirmation, receipt or invoice line for {product} from {brand}.",
    "Mention {product} in a sentence about a support case, a repair, a subscription renewal or a device setup, "
    "and {brand} as the company that makes it.",
    'Add a short app or account notification about {product} (e.g. "Your {product} ... on ...").',
]
INSTRUCTIONS = (
    "Rewrite the user's email with the cast of people, organizations, places, products and an address below.\n"
    "- Replace EVERY real person, organization, place and street address in the email with a cast member, "
    "consistently (the same original always becomes the same cast member). Keep the rest of the email as is: "
    "never put a name where the email had none, except for the one addition below.\n"
    "- Write each replacement in exactly the form of the original it replaces: the same casing (ALL CAPS, "
    'lower case), the same order and punctuation ("Surname, Given", "Surname Given"), initials where it had '
    "initials, a given name or surname alone where it had one, and the same characters around it.\n"
    "- In a Lotus Notes address (Name/HOU/ECT@ECT, Name/Corp/Enron@ENRON) replace only the name: keep the routing "
    "after the first slash exactly as written, and never tag it.\n"
    "- Then do this: {extra}\n"
    "- Wrap every mention of a cast member in a tag: <per> person, <org> organization, <loc> place (city, state, "
    "country), <adr> a full street address, <pro> product (the product name only, not its maker on its own). A person tag holds only the name (no Mr./Dr., no job title). A name "
    'may be written in any natural form: given name, surname, "Surname, Given", initials, all capitals.\n'
    "- Never tag anything that is not in the cast. Never leave a cast name untagged. Write email addresses as "
    "plain lowercase addresses (e.g. jsmith@example.com), never as <Name>; use angle brackets only for the tags.\n"
    "- Return only the rewritten email.\n\n"
    "Cast:\n{cast}"
)


class Person(BaseModel):
    """A fake person and the name parts the rewrite may use."""

    given: str
    middle: str = Field(default="")
    surname: str

    @property
    def full(self) -> str:
        """Given, middle and surname."""
        return " ".join(p for p in (self.given, self.middle, self.surname) if p)

    @property
    def words(self) -> set[str]:
        """Every word of the name, case-folded."""
        return {w.casefold() for w in _WORD.findall(self.full)}


class Cast(BaseModel):
    """The fakes one rewrite may use."""

    people: list[Person]
    orgs: list[str]
    places: list[str]
    address: str
    products: list[str] = Field(default=[])

    def describe(self) -> str:
        """The cast as the prompt lists it."""
        lines = [f"- person: {p.full}" for p in self.people]
        lines += [f"- organization: {o}" for o in self.orgs] + [f"- place: {p}" for p in self.places]
        lines += [f"- product: {p} (made by {self.orgs[0]})" for p in self.products]
        return "\n".join([*lines, f"- address: {self.address.replace(chr(10), ', ')}"])


@cache
def _faker(locale: str):  # noqa: ANN202 -- faker is an optional, offline-installed extra
    from faker import Faker

    return Faker(locale)


def fake_person(rng: random.Random) -> Person:
    """A fake person from a random locale, sometimes with a middle name."""
    fake = _faker(rng.choice(LOCALES))
    fake.seed_instance(rng.getrandbits(32))
    gender = rng.choice(["male", "female"])
    given = getattr(fake, f"first_name_{gender}")()
    middle = getattr(fake, f"first_name_{gender}")() if rng.random() < 0.2 else ""
    return Person(given=given, middle=middle, surname=fake.last_name())


def fake_cast(rng: random.Random, *, brands: list[str], products: dict[str, list[str]]) -> Cast:
    """Three or four people, a public brand (often with one of its `products`), a fake company, two places, an address."""
    us = _faker("en_US")
    us.seed_instance(rng.getrandbits(32))
    company = _faker(rng.choice(LOCALES))
    company.seed_instance(rng.getrandbits(32))
    city, state = us.city(), us.state()
    street = f"{us.street_address()}\n{city}, {us.state_abbr()} {us.zipcode()}"
    brand = rng.choice(list(products)) if products and rng.random() < 0.7 else rng.choice(brands)
    return Cast(
        people=[fake_person(rng) for _ in range(rng.choice([3, 3, 4]))],
        orgs=[brand, company.company()],
        places=[rng.choice([city, state, us.country()]), _faker("en_US").country()],
        address=street,
        products=[rng.choice(products[brand])] if brand in products else [],
    )


def email_body(path: Path, *, min_chars: int, max_chars: int) -> str | None:
    """The plain-text body of an .eml, cut at a paragraph break near `max_chars`; None if too short."""
    message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    part = message.get_body(preferencelist=("plain",))
    body = part.get_content().strip() if part else ""
    body = _EDRM_FOOTER.sub("", body.replace("\r\n", "\n")).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    if len(body) > max_chars:
        cut = body.rfind("\n\n", 0, max_chars)
        body = body[: cut if cut > min_chars else max_chars]
    return body if len(body) >= min_chars else None


def _pairs(rewritten: str) -> tuple[str, list[tuple[int, int, str]]]:
    """Text without tag markers, and each well-formed tag pair as `(start, end, tag)`; stray markers dropped."""
    markers = list(_MARKER.finditer(rewritten))
    text: list[str] = []
    pairs: list[tuple[int, int, str]] = []
    pos = length = 0
    opened: tuple[int, str] | None = None
    for i, marker in enumerate(markers):
        piece = rewritten[pos : marker.start()]
        text.append(piece)
        length += len(piece)
        pos = marker.end()
        closing, tag = marker.group(1) == "/", marker.group(2)
        following = markers[i + 1] if i + 1 < len(markers) else None
        if not closing and following and following.group(1) == "/" and following.group(2) == tag:
            opened = (length, tag)
        elif closing and opened and opened[1] == tag:
            pairs.append((opened[0], length, tag))
            opened = None
    text.append(rewritten[pos:])
    return "".join(text), pairs


def _fits(inner: str, *, tag: str, cast: Cast) -> bool:
    """Whether a tag's contents are a cast member of that kind."""
    words = [w.casefold() for w in _WORD.findall(inner)]
    names = set().union(*(p.words for p in cast.people))
    folded = inner.casefold()
    if not words:
        return False
    if tag == "per":
        return all(w in names or (len(w) == 1 and any(n.startswith(w) for n in names)) for w in words)
    if tag == "org":
        return any(o.casefold() in folded for o in cast.orgs)
    if tag == "pro":
        return any(p.casefold() in folded and len(folded) <= len(p) + 12 for p in cast.products)
    if tag == "loc":
        address = cast.address.casefold()
        return any(folded == p.casefold() for p in cast.places) or folded in address
    return cast.address.split()[0] in inner


def _name_runs(text: str, cast: Cast) -> list[tuple[int, int]]:
    """Untagged person names: runs of one person's name words joined by spaces or a comma ("Surname, Given")."""
    runs: list[tuple[int, int]] = []
    words = list(_WORD.finditer(text))
    i = 0
    while i < len(words):
        owners = [p for p in cast.people if len(words[i].group()) > 1 and words[i].group().casefold() in p.words]
        if not owners:
            i += 1
            continue
        start, end, j = words[i].start(), words[i].end(), i + 1
        while (
            j < len(words)
            and words[j].group().casefold() in owners[0].words
            and _JOIN.fullmatch(text[end : words[j].start()])
        ):
            end, j = words[j].end(), j + 1
        runs.append((start, end))
        i = j
    return runs


def _alone(text: str, start: int, end: int) -> bool:
    """Whether `text[start:end]` stands as words, not inside an email address, URL or path.

    A capitalised name before Lotus Notes routing (`Greg Wexley/HOU/ECT`) stands alone: the routing is not part of it.
    """
    before, after = text[start - 1 : start], text[end : end + 2]
    if text[start : start + 1].isupper() and before not in "@._-/\\+" and _NOTES_ROUTE.match(text, end):
        return True
    return not (
        before.isalnum()
        or before in "@._-/\\+"
        and before
        or after[:1].isalnum()
        or after[:1] in "@_-/+"
        and after[:1]
        or re.match(r"\.\w", after)
    )


def labelled(rewritten: str, cast: Cast) -> tuple[str, list[dict]] | None:
    """Plain text and spans: Gemma's tags where they hold a cast member, plus every untagged cast mention.

    None when a tag holds something outside the cast (an original name the rewrite tagged).
    """
    text, pairs = _pairs(rewritten)
    if _BRACKETED.search(text):
        return None
    spans: list[dict] = []
    for start, end, tag in pairs:
        inner = text[start:end]
        lead = len(inner) - len(inner.lstrip()) + (len(m.group()) if (m := _TITLES.match(inner.strip())) else 0)
        start, end = start + lead, end - (len(inner) - len(inner.rstrip()))
        if tag != "per" and (text[start - 1 : start] in "/\\" and start or text[end : end + 1] in ("/", "\\", "@")):
            continue  # Notes routing (`/Corp/Enron@ENRON`) names no entity
        if tag == "org" and any(p.casefold() in text[start:end].casefold() for p in cast.products):
            tag = "pro"
        if not _fits(text[start:end], tag=tag, cast=cast):
            return None
        spans.append({"start": start, "end": end, "label": LABEL_OF[tag]})

    def free(a: int, b: int) -> bool:
        return all(b <= s["start"] or a >= s["end"] for s in spans)

    for a, b in _name_runs(text, cast):
        if free(a, b) and _alone(text, a, b):
            spans.append({"start": a, "end": b, "label": PERSON})
    for names, label in ((cast.products, PRODUCT), (cast.orgs, ORG), (cast.places, PLACE)):
        for name in names:
            for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I):
                if not _alone(text, m.start(), m.end()):
                    continue
                if free(m.start(), m.end()):
                    spans.append({"start": m.start(), "end": m.end(), "label": label})
                elif label == PRODUCT and not any(
                    s["start"] <= m.start() and m.end() <= s["end"] and s["label"] == PRODUCT for s in spans
                ):
                    return None
    spans.sort(key=lambda s: s["start"])
    return (text, spans) if spans else None


def leftovers(*, model, text: str, spans: list[dict], min_score: float) -> bool:  # noqa: ANN001 -- NerdModel
    """True when nerd finds an entity outside every tagged span (an original name the rewrite kept)."""
    found = model.infer_batch([text], threshold=min_score, label_floors={})[0]
    return any(all(s.end_offset <= t["start"] or s.start_offset >= t["end"] for t in spans) for s in found)


async def rewrite(client: AsyncOpenAI, *, model: str, body: str, cast: Cast, extra: str) -> str | None:
    """The model's tagged rewrite, or None after two failed calls."""
    for attempt in range(2):
        try:
            completion = await client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": INSTRUCTIONS.format(extra=extra, cast=cast.describe())},
                    {"role": "user", "content": body},
                ],
                temperature=0.4,
                max_tokens=4096,
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )
            return completion.choices[0].message.content
        except APIError as error:
            logger.warning(f"rewrite failed (attempt {attempt + 1}): {error}")
    return None


async def main_async(
    *,
    enron: Path,
    out: Path,
    brands_path: Path,
    products_path: Path | None,
    n: int,
    concurrency: int,
    min_chars: int,
    max_chars: int,
    model_dir: str,
    min_score: float,
) -> None:
    """Rewrite `n` sampled Enron emails with fake casts, keeping the clean ones."""
    from nerd.model import NerdModel

    from cipher.schemas._base.common import ModelDevice

    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    client = AsyncOpenAI(base_url=os.environ["LLM__BASE_URL"], api_key=os.environ.get("VLLM_API_KEY") or "local")
    llm = os.environ["LLM__MODEL"]
    brands = json.loads(brands_path.read_text())
    products: dict[str, list[str]] = json.loads(products_path.read_text()) if products_path else {}
    nerd = NerdModel(model_dir, device=ModelDevice("cuda"))
    paths = sorted(enron.glob("*/native_*/*.eml"), key=lambda p: hashlib.md5(p.name.encode()).hexdigest())
    done = (
        {json.loads(line)["doc_id"] for line in out.read_text().split("\n") if line.strip()} if out.exists() else set()
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    jobs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for path in paths:
        if len(jobs) >= n:
            break
        body = email_body(path, min_chars=min_chars, max_chars=max_chars)
        key = hashlib.md5((body or "").encode()).hexdigest()
        if body and key not in seen:
            seen.add(key)
            if path.stem not in done:
                jobs.append((path.stem, body))
    logger.info(f"{len(done)} done, {len(jobs)} to rewrite")
    limit = asyncio.Semaphore(concurrency)
    kept = 0

    async def one(doc_id: str, body: str) -> None:
        nonlocal kept
        rng = random.Random(doc_id)
        cast = fake_cast(rng, brands=brands, products=products)
        extras = PRODUCT_EXTRAS if cast.products and rng.random() < 0.7 else EXTRAS
        extra = rng.choice(extras).format(
            sender=cast.people[0].full, company=cast.orgs[1], brand=cast.orgs[0], product=next(iter(cast.products), "")
        )
        async with limit:
            rewritten = await rewrite(client, model=llm, body=body, cast=cast, extra=extra)
        if rewritten is None:
            return
        result = labelled(rewritten, cast)
        problem = "tags" if result is None else ""
        if result and leftovers(model=nerd, text=result[0], spans=result[1], min_score=min_score):
            problem = "leftover"
        row: dict[str, object] = {"doc_id": doc_id, "kept": not problem, "problem": problem}
        if result and not problem:
            row |= {"text": result[0], "spans": result[1]}
            kept += 1
        with out.open("a") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    await tqdm.gather(*(one(d, b) for d, b in jobs), desc="rewrite")
    logger.info(f"kept {kept} of {len(jobs)}")


def main() -> None:
    """Parse arguments and rewrite."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("enron", type=Path, help="EDRM Enron folder (*/native_*/*.eml)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--brands", type=Path, required=True, help="JSON list of public organization names")
    parser.add_argument("--products", type=Path, help="JSON {brand: [its public products]}; often one joins the cast")
    parser.add_argument("--n", type=int, default=4000)
    parser.add_argument("--concurrency", type=int, default=24)
    parser.add_argument("--min-chars", type=int, default=200)
    parser.add_argument("--max-chars", type=int, default=2500)
    parser.add_argument("--model-dir", default=model_path(ModelFile.NERD))
    parser.add_argument("--min-score", type=float, default=0.6, help="nerd spans outside tags at this score drop a row")
    args = parser.parse_args()
    asyncio.run(
        main_async(
            enron=args.enron,
            out=args.out,
            brands_path=args.brands,
            products_path=args.products,
            n=args.n,
            concurrency=args.concurrency,
            min_chars=args.min_chars,
            max_chars=args.max_chars,
            model_dir=args.model_dir,
            min_score=args.min_score,
        )
    )


if __name__ == "__main__":
    main()
