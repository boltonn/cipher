"""Fake street addresses as each target country really writes them, for translated training text.

Formats come from `analytics/nerd/address-formats.md`: the parts' order (postcode first or last, Chinese
large-to-small, Persian route chains), the country's own words in full or abbreviated, its postcode shape,
and the dirt real text has (no space after a dot, all caps, missing parts, Persian or Arabic-Indic digits).
Towns are real ones from the offline GeoNames file in their native spelling; street names mix the
language's surnames (Faker, where it has the language) with common street names.
"""

import csv
import io
import random
import re
import zipfile
from collections.abc import Callable
from functools import cache
from pathlib import Path

GEONAMES_ZIP = Path(__file__).resolve().parents[5] / "libs/cipher-places/data/src/cities15000.zip"

# language -> (countries its addresses come from, Faker locale for surnames or None)
LANGUAGES: dict[str, tuple[tuple[str, ...], str | None]] = {
    "rus": (("RU", "RU", "RU", "BY", "KZ"), "ru_RU"),
    "ukr": (("UA",), "uk_UA"),
    "bel": (("BY",), "ru_RU"),
    "kaz": (("KZ",), "ru_RU"),
    "bul": (("BG",), "bg_BG"),
    "srp": (("RS",), None),
    "mkd": (("MK",), None),
    "ara": (("SA", "AE", "EG", "IQ", "JO", "SY", "LB", "MA", "DZ"), "ar_SA"),
    "fas": (("IR",), "fa_IR"),
    "zho": (("CN",), "zh_CN"),
}
_COMMON_STREETS = {
    "rus": "Центральная|Садовая|Школьная|Мира|Лесная|Новая|Молодёжная|Советская|Зелёная|Набережная|Заводская|Полевая",
    "ukr": "Центральна|Садова|Шкільна|Миру|Лісова|Нова|Молодіжна|Зелена|Набережна|Шевченка|Франка|Соборна",
    "bel": "Цэнтральная|Садовая|Школьная|Міру|Лясная|Новая|Маладзёжная|Зялёная|Набярэжная|Купалы|Коласа",
    "kaz": "Абай|Сәтбаев|Достық|Тәуелсіздік|Бейбітшілік|Жібек жолы|Қабанбай батыр|Төле би|Әл-Фараби|Республика",
    "bul": "Васил Левски|Христо Ботев|Шипка|Витоша|Раковски|Граф Игнатиев|Оборище|Стамболийски|Цар Симеон",
    "srp": "Николе Тесле|Вука Караџића|Краља Петра|Душанова|Цара Лазара|Његошева|Бранкова|Војводе Мишића",
    "mkd": "Македонија|Илинденска|Партизанска|Гоце Делчев|Даме Груев|Никола Карев|Климент Охридски|Пиринска",
    "ara": "الملك فهد|الأمير سلطان|التحرير|الجمهورية|النيل|الحرية|الاستقلال|الملك عبدالله|الجامعة|السلام",
    "fas": "ولیعصر|آزادی|انقلاب|گلستان|شهید بهشتی|فردوسی|حافظ|نیلوفر|بهار|لاله|مطهری|کارگر",
    "zho": "人民|解放|建设|中山|和平|文化|新华|胜利|光明|长江|黄河|科技|东风|学府",
}
_PERSIAN_LETTERS = re.compile(r"[پچژگکی]")
_ARABIC = re.compile(r"[؀-ۿ]")
_PURE_ARABIC = re.compile(r"^[\u0621-\u064a\s]+$")
_HAN = re.compile(r"[一-鿿]")
_CYRILLIC = re.compile(r"^[Ѐ-ӿ\s'-]+$")
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


@cache
def _towns(country: str, lang: str) -> list[str]:
    """Native spellings of the country's towns of 15k+ people."""
    native: Callable[[str], bool]
    if lang in ("rus", "ukr", "bel", "kaz", "bul", "srp", "mkd"):
        letters = {"ukr": "іїєґ", "bel": "ўі", "kaz": "әғқңөұүі", "srp": "ђћј", "mkd": "ѓќѕј"}.get(lang, "")
        if lang == "rus":
            native = lambda n: bool(_CYRILLIC.match(n)) and not re.search("[іїєґўәғқңөұүһђћјѓќѕ]", n.lower())  # noqa: E731
        else:
            native = lambda n: bool(_CYRILLIC.match(n)) and (not letters or any(c in n.lower() for c in letters))  # noqa: E731
        fallback = lambda n: bool(_CYRILLIC.match(n))  # noqa: E731
    elif lang == "fas":
        native = lambda n: bool(_ARABIC.search(n)) and bool(_PERSIAN_LETTERS.search(n))  # noqa: E731
        fallback = lambda n: bool(_ARABIC.search(n))  # noqa: E731
    elif lang == "ara":
        native = lambda n: bool(_PURE_ARABIC.match(n))  # noqa: E731
        fallback = native
    else:
        native = lambda n: bool(_HAN.search(n)) and len(n) <= 6  # noqa: E731
        fallback = native
    towns = []
    with zipfile.ZipFile(GEONAMES_ZIP) as archive, archive.open("cities15000.txt") as raw:
        for row in csv.reader(io.TextIOWrapper(raw, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
            if row[8] != country:
                continue
            names = row[3].split(",")
            pick = next((n for n in names if native(n)), None) or next((n for n in names if fallback(n)), None)
            if pick:
                towns.append(pick)
    return towns


@cache
def _faker(locale: str):  # noqa: ANN202 -- faker is an optional, offline-installed extra
    from faker import Faker

    return Faker(locale)


def _street_name(lang: str, rng: random.Random) -> str:
    locale = LANGUAGES[lang][1]
    if locale and rng.random() < 0.5:
        fake = _faker(locale)
        fake.seed_instance(rng.random())
        return fake.last_name()
    return rng.choice(_COMMON_STREETS[lang].split("|"))


def _n(rng: random.Random, low: int = 1, high: int = 120) -> str:
    return str(rng.randint(low, high))


def _digits(rng: random.Random, count: int, *, first: str | None = None) -> str:
    return (first or str(rng.randint(1, 9))) + "".join(str(rng.randint(0, 9)) for _ in range(count - 1))


def _join(parts: list[str], rng: random.Random, *, sep: str = ", ") -> str:
    text = sep.join(p for p in parts if p)
    if rng.random() < 0.15:
        text = text.replace(". ", ".")  # `ул.Лесная,д.5`
        text = text.replace(", ", ",") if rng.random() < 0.5 else text
    return text.upper() if rng.random() < 0.08 else text


def _cyrillic(lang: str, country: str, rng: random.Random) -> str:
    town = rng.choice(_towns(country, lang))
    street = _street_name(lang, rng)
    if lang in ("bul", "mkd", "srp"):
        street_type = rng.choice(
            {"bul": ["ул.", "бул.", "ул."], "mkd": ["ул.", "бул.", "ул."], "srp": ["", "", "ул.", "бул."]}[lang]
        )
        quoted = f"„{street}“" if lang != "srp" and rng.random() < 0.5 else street
        number = f"{rng.choice(['', '№ ', 'бр. '])}{_n(rng)}"
        postcode = _digits(rng, 4 if lang != "srp" else 5)
        if lang == "bul" and rng.random() < 0.35:
            estate = f"ж.к. {rng.choice(_COMMON_STREETS['bul'].split('|'))}"
            block = f"бл. {_n(rng, 1, 300)}, вх. {rng.choice('АБВГ')}, ет. {_n(rng, 1, 12)}, ап. {_n(rng, 1, 90)}"
            return _join([estate, block, f"{postcode} {town}"], rng)
        unit = f"стан {_n(rng, 1, 40)}" if lang == "srp" and rng.random() < 0.3 else ""
        line = f"{street_type} {quoted} {number}".strip()
        place = f"{postcode} {town}" if rng.random() < 0.8 else town
        return _join([line, unit, place], rng)
    street_word = {"ukr": ["вул.", "вулиця", "просп.", "бульв.", "пров."], "kaz": ["көшесі", "даңғылы"]}.get(
        lang, ["ул.", "улица", "пр-т", "просп.", "пер.", "б-р"]
    )
    street_type = rng.choice(street_word)
    street_part = f"{street} {street_type}" if lang == "kaz" or rng.random() < 0.2 else f"{street_type} {street}"
    house_word = {"ukr": ["буд.", "буд. ", ""], "kaz": ["үй ", ""]}.get(lang, ["д.", "д. ", "дом ", ""])
    house = f"{rng.choice(house_word)}{_n(rng)}{rng.choice(['', '', 'А', '/2', ' к. 2', ' корп. 1', ' стр. 3'])}"
    flat_word = {"ukr": "кв.", "kaz": "пәтер"}.get(lang, "кв.")
    flat = (
        f"{flat_word} {_n(rng, 1, 300)}"
        if rng.random() < 0.5
        else (f"оф. {_n(rng, 1, 900)}" if rng.random() < 0.3 else "")
    )
    town_word = {"ukr": "м.", "kaz": ""}.get(lang, "г.")
    town_part = f"{town} қ." if lang == "kaz" and rng.random() < 0.5 else f"{town_word} {town}".strip()
    if country == "KZ" and rng.random() < 0.4:
        postcode = f"{rng.choice('ABCDEFGHJKLMNPRSTVXYZ')}{_digits(rng, 2, first='0')}{rng.choice('ABCDEFGHJKLMNPRSTVXYZ')}{rng.randint(0, 9)}{rng.choice('ABCDEFGHJKLMNPRSTVXYZ')}{rng.randint(0, 9)}"
    else:
        postcode = _digits(rng, 5 if country == "UA" else 6, first="2" if country == "BY" else None)
    if rng.random() < 0.15:
        return _join([f"а/я {_n(rng, 1, 999)}", town_part, postcode], rng)
    parts = [street_part, house, flat]
    return _join([postcode, town_part, *parts] if rng.random() < 0.55 else [*parts, town_part, postcode], rng)


def _arabic(country: str, rng: random.Random) -> str:
    town = rng.choice(_towns(country, "ara"))
    street = f"{rng.choice(['شارع', 'ش', 'طريق'])} {_street_name('ara', rng)}"
    district = f"حي {rng.choice(_COMMON_STREETS['ara'].split('|'))}"
    digits = _AR_DIGITS if rng.random() < 0.5 else str.maketrans("", "")
    if country == "AE" or rng.random() < 0.2:
        parts = [
            f"{rng.choice(['مكتب', 'شقة'])} {_n(rng, 1, 900)}",
            f"برج {_street_name('ara', rng)}",
            f"ص.ب {_n(rng, 100, 99999)}",
            town,
        ]
    elif country == "SA":
        parts = [
            town,
            district,
            street,
            f"مبنى {_digits(rng, 4)}",
            f"الرقم الإضافي {_digits(rng, 4)}",
            f"الرمز البريدي {_digits(rng, 5, first='1')}",
        ]
    elif country == "IQ":
        parts = [town, district, f"محلة {_n(rng, 100, 999)}", f"زقاق {_n(rng, 1, 60)}", f"دار {_n(rng, 1, 90)}"]
    else:
        parts = [f"{rng.choice(['عمارة', 'مبنى', ''])} {_n(rng)}".strip(), street, district, town]
        if rng.random() < 0.4:
            parts.append(_digits(rng, 7 if country == "EG" else 5))
    sep = rng.choice(["، ", " - ", "، "])
    return _join(parts, rng, sep=sep).translate(digits)


def _persian(rng: random.Random) -> str:
    town = rng.choice(_towns("IR", "fas"))
    parts = [
        town,
        f"{rng.choice(['میدان', 'بلوار'])} {_street_name('fas', rng)}" if rng.random() < 0.5 else "",
        f"{rng.choice(['خیابان', 'خ.'])} {_street_name('fas', rng)}",
        f"{rng.choice(['کوچه', 'ک.'])} {_street_name('fas', rng)}" if rng.random() < 0.7 else "",
        f"{rng.choice(['پلاک', 'پ.', 'پلاک'])} {_n(rng)}",
        f"طبقه {_n(rng, 1, 12)}" if rng.random() < 0.5 else "",
        f"واحد {_n(rng, 1, 40)}" if rng.random() < 0.4 else "",
    ]
    if rng.random() < 0.5:
        code = _digits(rng, 10)
        parts.append(f"کد پستی: {code[:5]}-{code[5:]}" if rng.random() < 0.5 else f"کدپستی {code}")
    text = _join(parts, rng, sep=rng.choice(["، ", " - ", "،"]))
    return text.translate(_FA_DIGITS) if rng.random() < 0.6 else text


def _chinese(rng: random.Random) -> str:
    town = rng.choice(_towns("CN", "zho")).removesuffix("市") + "市"
    district = rng.choice(["朝阳", "海淀", "南山", "浦东新", "天河", "高新", "江北", "武侯", "鼓楼", "西湖"]) + "区"
    road = _street_name("zho", rng) + rng.choice(["路", "街", "大道", "路", "东路", "南路"])
    number = f"{_n(rng, 1, 999)}号"
    building = rng.choice(["", f"{_n(rng, 1, 30)}号楼", f"{rng.choice('ABCDE')}座", f"{_n(rng, 1, 20)}栋"])
    unit = rng.choice(["", f"{_n(rng, 1, 6)}单元", ""])
    room = rng.choice(["", f"{_n(rng, 1, 30)}{rng.randint(1, 9):02d}室", f"{_n(rng, 1, 40)}F"])
    postcode = rng.choice(["", f" 邮编：{_digits(rng, 6)}", f"（{_digits(rng, 6)}）"])
    return f"{town}{district}{road}{number}{building}{unit}{room}{postcode}"


def fake_address(lang: str, rng: random.Random, *, country: str | None = None) -> str:
    """One fake address of `country` (else a random country that writes `lang`), in one of its real forms."""
    countries, _ = LANGUAGES[lang]
    country = country or rng.choice(countries)
    if lang == "zho":
        return _chinese(rng)
    if lang == "fas":
        return _persian(rng)
    if lang == "ara":
        return _arabic(country, rng)
    return _cyrillic(lang, country, rng)
