"""The sample files a computer is timed on (`cipher check-computer`): made up, and the same every time.

The folder can hold any files: replace or add to them, and later checks time those instead.
"""

import csv
import itertools
import random
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from PIL.Image import Image

EMAILS = 120
DOCUMENTS = 24
SCANS = 24
PHOTOS = 54
PORTRAITS = 24
LOGOS = 12
IDENTITY_DOCUMENTS = 16
SCREENSHOTS = 12
TABLES = 6
CONTACTS = 12
ARCHIVES = 2

_SYLLABLES = ("bra", "del", "fen", "gor", "hul", "jas", "kip", "lom", "mur", "nev", "pol", "quin", "rost", "tav", "wex")
_WORDS: list[str] = [
    "account",
    "agreement",
    "analysis",
    "approval",
    "arrival",
    "balance",
    "budget",
    "building",
    "carrier",
    "change",
    "client",
    "company",
    "confirm",
    "contract",
    "copy",
    "cost",
    "customer",
    "date",
    "delay",
    "delivery",
    "department",
    "design",
    "discount",
    "document",
    "draft",
    "engine",
    "equipment",
    "estimate",
    "export",
    "factory",
    "final",
    "freight",
    "goods",
    "group",
    "import",
    "increase",
    "information",
    "inspection",
    "invoice",
    "issue",
    "item",
    "letter",
    "list",
    "machine",
    "maintenance",
    "manager",
    "market",
    "material",
    "meeting",
    "message",
    "network",
    "number",
    "office",
    "order",
    "package",
    "payment",
    "permit",
    "plan",
    "port",
    "price",
    "process",
    "product",
    "project",
    "proposal",
    "purchase",
    "quality",
    "quarter",
    "question",
    "rate",
    "receipt",
    "record",
    "region",
    "repair",
    "report",
    "request",
    "review",
    "route",
    "sample",
    "schedule",
    "section",
    "service",
    "shipment",
    "site",
    "staff",
    "stock",
    "storage",
    "supplier",
    "supply",
    "system",
    "team",
    "technical",
    "test",
    "ticket",
    "total",
    "trade",
    "transport",
    "update",
    "vehicle",
    "visit",
    "warehouse",
    "week",
    "work",
]  # noqa: SIM905
_FOREIGN = (
    "Por favor confirme la entrega del pedido {number} antes del viernes, porque el almacén cierra temprano.",
    "Просим подтвердить получение груза {number} и сообщить дату следующей поставки на склад.",
    "Merci de vérifier la facture {number} et de nous envoyer le contrat signé avant la fin du mois.",
)


@dataclass(frozen=True)
class _Writer:
    """Writes made-up text."""

    random: random.Random

    def name(self) -> str:
        first, last = ("".join(self.random.choices(_SYLLABLES, k=2)).capitalize() for _ in range(2))
        return f"{first} {last}"

    def address(self, name: str) -> str:
        return f"{name.lower().replace(' ', '.')}@example.com"

    def phone(self) -> str:
        return f"+1 {self.random.randint(201, 989)}-555-01{self.random.randint(0, 99):02d}"

    def sentence(self) -> str:
        words: list[str] = self.random.choices(_WORDS, k=self.random.randint(7, 16))
        ending = self.random.random()
        if ending < 0.12:
            words += ["for", self.name()]
        elif ending < 0.18:
            words += ["call", self.phone()]
        return f"{' '.join(words).capitalize()}."

    def paragraph(self) -> str:
        return " ".join(self.sentence() for _ in range(self.random.randint(3, 7)))

    def text(self, paragraphs: int) -> str:
        return "\n\n".join(self.paragraph() for _ in range(paragraphs))

    def foreign_text(self) -> str:
        lines = [line.format(number=self.random.randint(10_000, 99_999)) for line in _FOREIGN]
        return "\n\n".join(lines)


def _email(writer: _Writer, *, index: int) -> bytes:
    sender, recipient = writer.name(), writer.name()
    message = EmailMessage()
    message["From"] = f"{sender} <{writer.address(sender)}>"
    message["To"] = f"{recipient} <{writer.address(recipient)}>"
    message["Subject"] = writer.sentence().rstrip(".")
    message["Date"] = format_datetime(datetime(2024, 1, 1, 9, tzinfo=UTC) + timedelta(hours=7 * index))
    message["Message-ID"] = f"<{writer.random.getrandbits(64):x}@example.com>"
    body = writer.text(writer.random.randint(1, 6))
    if index % 8 == 0:
        body += f"\n\n{writer.foreign_text()}"
    message.set_content(f"{body}\n\nRegards,\n{sender}\n{writer.phone()}\n{writer.address(sender)}\n")
    return message.as_bytes()


def _document(writer: _Writer) -> bytes:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    buffer = BytesIO()
    style = getSampleStyleSheet()["BodyText"]
    paragraphs = writer.text(writer.random.randint(15, 45)).split("\n\n")
    SimpleDocTemplate(buffer).build([Paragraph(paragraph, style) for paragraph in paragraphs])
    return buffer.getvalue()


def _page(writer: _Writer, *, width: int, height: int) -> "Image":
    """A picture of a page of text."""
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("RGB", (width, height), "white")
    pen, font = ImageDraw.Draw(page), ImageFont.load_default(size=height // 60)
    for line in range((height - 160) // (height // 40)):
        words = " ".join(writer.random.choices(_WORDS, k=9))
        pen.text((80, 80 + line * (height // 40)), words, fill="black", font=font)
    return page


def _scan(writer: _Writer) -> bytes:
    buffer = BytesIO()
    first, *rest = [_page(writer, width=1654, height=2339) for _ in range(3)]
    first.save(buffer, format="PDF", save_all=True, append_images=rest, resolution=200)
    return buffer.getvalue()


def _photo(writer: _Writer) -> bytes:
    """A landscape at a phone photo's size: hills under a sky."""
    from PIL import Image

    noise = np.random.default_rng(writer.random.getrandbits(32))
    height, width = 384, 512
    down, across = np.mgrid[0:height, 0:width]
    top, bottom = noise.integers((30, 80, 150), (90, 140, 220)), noise.integers((180, 190, 200), (250, 230, 240))
    pixels = top + (bottom - top) * (down[..., None] / height)
    for hill in range(3):
        waves = zip(noise.uniform(60, 220, 3), noise.uniform(0, 7, 3), noise.uniform(4, 16, 3), strict=True)
        ridge = height * (0.45 + 0.17 * hill) + sum(size * np.sin(across / span + at) for span, at, size in waves)
        pixels[down > ridge] = noise.integers((40, 80, 40), (110, 140, 80)) * (1 - 0.22 * hill)
    pixels = (pixels + noise.normal(0, 7, pixels.shape)).clip(0, 255).astype(np.uint8)
    buffer = BytesIO()
    Image.fromarray(pixels).resize((2048, 1536), Image.Resampling.BICUBIC).save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()


def _portrait(writer: _Writer) -> bytes:
    """A landscape with one to three people in it: NASA's portrait of Eileen Collins, in the public domain."""
    from PIL import Image

    photo = Image.open(BytesIO(_photo(writer)))
    with files("cipher.orchestration").joinpath("assets/portrait.jpg").open("rb") as handle:
        person = Image.open(handle).convert("RGB")
    for place in range(writer.random.randint(1, 3)):
        side = writer.random.randint(380, 620)
        photo.paste(person.resize((side, side)), (30 + place * 680, writer.random.randint(300, 900)))
    buffer = BytesIO()
    photo.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()


def _logo(writer: _Writer) -> bytes:
    """A company's logo: a sign in a ring, over its name."""
    from PIL import Image, ImageDraw, ImageFont

    color = tuple(writer.random.randint(10, 170) for _ in range(3))
    logo = Image.new("RGB", (640, 640), "white")
    pen = ImageDraw.Draw(logo)
    pen.ellipse((170, 60, 470, 360), outline=color, width=26)
    pen.regular_polygon((320, 210, 92), n_sides=writer.random.randint(3, 6), rotation=30, fill=color)
    name = writer.random.choice(_SYLLABLES) + writer.random.choice(_SYLLABLES)
    pen.text((320, 480), name.upper(), fill=color, font=ImageFont.load_default(size=96), anchor="mm")
    buffer = BytesIO()
    logo.save(buffer, format="PNG")
    return buffer.getvalue()


def _check_digit(text: str) -> str:
    """The check digit passports use (ICAO 9303)."""
    values = (0 if letter == "<" else int(letter, 36) for letter in text)
    return str(sum(value * weight for value, weight in zip(values, itertools.cycle((7, 3, 1)), strict=False)) % 10)


def _passport_zone(
    *, surname: str, given_name: str, number: str, born: datetime, sex: str, expires: datetime
) -> list[str]:
    """The two machine-readable lines at the foot of a passport."""
    birth, expiry = (f"{day:%y%m%d}" + _check_digit(f"{day:%y%m%d}") for day in (born, expires))
    line = f"{number}{_check_digit(number)}UTO{birth}{sex}{expiry}{'<' * 14}0"
    line += _check_digit(line[:10] + line[13:20] + line[21:43])
    return [f"P<UTO{surname}<<{given_name}".ljust(44, "<"), line]


def _identity_document(writer: _Writer) -> bytes:
    """A photo of a made-up person's passport from Utopia, the country on ICAO's specimens."""
    from PIL import Image, ImageDraw, ImageFont

    given_name, surname = writer.name().upper().split()
    sex, number = writer.random.choice("FM"), f"X{writer.random.randint(10**7, 10**8 - 1)}"
    born = datetime(1960, 1, 1, tzinfo=UTC) + timedelta(days=writer.random.randint(0, 15_000))
    expires = datetime(2031, 1, 1, tzinfo=UTC) + timedelta(days=writer.random.randint(0, 1_500))
    zone = _passport_zone(surname=surname, given_name=given_name, number=number, born=born, sex=sex, expires=expires)

    photo = Image.new("RGB", (1600, 1200), (96, 78, 62))
    pen = ImageDraw.Draw(photo)
    pen.rounded_rectangle((90, 90, 1510, 1110), radius=28, fill=(226, 232, 238))
    pen.text((140, 120), "UTOPIA", fill=(40, 60, 110), font=ImageFont.load_default(size=54))
    pen.text((880, 120), "PASSPORT  SPECIMEN", fill=(40, 60, 110), font=ImageFont.load_default(size=54))
    pen.rectangle((140, 230, 520, 730), fill=(196, 206, 216))
    pen.ellipse((230, 300, 430, 540), fill=(214, 176, 148))
    pen.pieslice((160, 560, 500, 900), start=180, end=360, fill=(70, 82, 104))
    captions, values = ImageFont.load_default(size=26), ImageFont.load_default(size=40)
    fields = (
        ("Passport No.", number),
        ("Surname", surname),
        ("Given names", given_name),
        ("Nationality", "UTOPIAN"),
        ("Date of birth", f"{born:%d %b %Y}".upper()),
        ("Sex", sex),
        ("Date of expiry", f"{expires:%d %b %Y}".upper()),
    )
    for line, (caption, value) in enumerate(fields):
        pen.text((580, 226 + line * 96), caption, fill=(90, 100, 120), font=captions)
        pen.text((580, 256 + line * 96), value, fill="black", font=values)
    for line, text in enumerate(zone):
        for column, letter in enumerate(text):
            pen.text((140 + column * 30, 950 + line * 66), letter, fill="black", font=ImageFont.load_default(size=42))
    buffer = BytesIO()
    photo.rotate(writer.random.uniform(-3, 3), Image.Resampling.BICUBIC, fillcolor=(96, 78, 62)).save(
        buffer, format="JPEG", quality=90
    )
    return buffer.getvalue()


def _screenshot(writer: _Writer) -> bytes:
    buffer = BytesIO()
    _page(writer, width=1280, height=800).save(buffer, format="PNG")
    return buffer.getvalue()


def _contact(writer: _Writer) -> bytes:
    name = writer.name()
    first, last = name.split()
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{last};{first};;;", f"FN:{name}", f"TEL:{writer.phone()}"]
    return "\r\n".join([*lines, f"EMAIL:{writer.address(name)}", "END:VCARD", ""]).encode()


def _write_table(writer: _Writer, path: Path) -> None:
    with path.open("w", newline="") as handle:
        rows = csv.writer(handle)
        rows.writerow(["name", "email", "phone", "item", "amount"])
        for _ in range(400):
            name = writer.name()
            item = writer.random.choice(_WORDS)
            rows.writerow([name, writer.address(name), writer.phone(), item, writer.random.randint(10, 9_999)])


def write_sample_files(folder: Path) -> int:
    """Fill `folder` with the sample files; returns how many."""
    writer = _Writer(random=random.Random(0))
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(EMAILS):
        (folder / f"email-{index:03d}.eml").write_bytes(_email(writer, index=index))
    for index in range(DOCUMENTS):
        (folder / f"document-{index:02d}.pdf").write_bytes(_document(writer))
    for index in range(SCANS):
        (folder / f"scan-{index:02d}.pdf").write_bytes(_scan(writer))
    for index in range(PHOTOS):
        (folder / f"photo-{index:02d}.jpg").write_bytes(_photo(writer))
    for index in range(IDENTITY_DOCUMENTS):
        (folder / f"identity-document-{index:02d}.jpg").write_bytes(_identity_document(writer))
    for index in range(SCREENSHOTS):
        (folder / f"screenshot-{index:02d}.png").write_bytes(_screenshot(writer))
    for index in range(CONTACTS):
        (folder / f"contact-{index:02d}.vcf").write_bytes(_contact(writer))
    for index in range(TABLES):
        _write_table(writer, folder / f"table-{index}.csv")
    for index in range(PORTRAITS):
        (folder / f"portrait-{index:02d}.jpg").write_bytes(_portrait(writer))
    for index in range(LOGOS):
        (folder / f"logo-{index:02d}.png").write_bytes(_logo(writer))
    for index in range(ARCHIVES):
        with zipfile.ZipFile(folder / f"archive-{index}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for member in range(10):
                archive.writestr(f"message-{member}.eml", _email(writer, index=member))
    images = PHOTOS + PORTRAITS + LOGOS + IDENTITY_DOCUMENTS + SCREENSHOTS
    return EMAILS + DOCUMENTS + SCANS + images + CONTACTS + TABLES + ARCHIVES
