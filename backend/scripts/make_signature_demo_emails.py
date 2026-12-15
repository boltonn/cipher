#!/usr/bin/env python3
"""Write synthetic multilingual .eml files with signature blocks, for testing `extract-signatures`.

Eight languages / five scripts. Each sender writes a few emails; some quote a
colleague's reply (whose signature must NOT be attributed to the sender), and some
carry the header display name in Latin while the signature is in native script --
the common real-world mismatch. Some signatures carry a division / department, a street
address and a website, and one colleague per company never signs (only their email
domain ties them to it). All people and companies are fictional.

Usage:
    uv run python scripts/make_signature_demo_emails.py ~/data/cipher/signatures-demo
    cipher create-dataset --name "signatures-demo (synthetic)"
    cipher load-files ~/data/cipher/signatures-demo --dataset-name "signatures-demo (synthetic)"
"""

from __future__ import annotations

import random
import sys
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from pathlib import Path

# language: (greeting, body, sign-off, domain, [(header name, signature name, title, org line)])
SENDERS: dict[str, tuple[str, str, str, str, list[tuple[str, str, str, str]]]] = {
    "en": (
        "Hi all,",
        "Please find the revised berth schedule attached. Let me know if the window works.",
        "Best regards,",
        "halcyon-maritime.com",
        [
            ("Rosa Lindqvist", "Rosa Lindqvist", "Senior Analyst, Treasury", "Halcyon Maritime Group"),
            (
                "Tariq Mansour",
                "Tariq Mansour",
                "Port Captain, Fleet Operations",
                "Halcyon Shipping | Halcyon Maritime Group\n12 Wilhelminakade, 3072 AP Rotterdam",
            ),
            ("Mei Zhou", "Mei Zhou", "Head of Customs Brokerage", "Halcyon Port Services Ltd"),
        ],
    ),
    "de": (
        "Hallo zusammen,",
        "anbei der überarbeitete Liegeplatzplan. Bitte gebt mir Bescheid, ob das Zeitfenster passt.",
        "Mit freundlichen Grüßen",
        "nordhafen-logistik.de",
        [
            (
                "Jonas Becker",
                "Jonas Becker",
                "Leiter Disposition | Geschäftsbereich Kontraktlogistik",
                "Nordhafen Logistik GmbH\nAm Kai 4, 20457 Hamburg\nwww.nordhafen-logistik.de",
            ),
            ("Ulla Berg", "Ulla Berg", "Prokuristin | Finanzen", "Nordhafen Logistik GmbH"),
        ],
    ),
    "fr": (
        "Bonjour à tous,",
        "Veuillez trouver ci-joint le planning révisé des postes à quai. Merci de confirmer le créneau.",
        "Cordialement,",
        "portuaire-marseille.fr",
        [
            ("Quentin Dubois", "Quentin Dubois", "Responsable des opérations", "Société Portuaire de Marseille"),
            ("Nadia Haddad", "Nadia Haddad", "Juriste, Service Conformité", "Société Portuaire de Marseille"),
        ],
    ),
    "es": (
        "Hola a todos,",
        "Adjunto el calendario de atraques revisado. Avísenme si la ventana les conviene.",
        "Saludos cordiales,",
        "navieraatlantico.es",
        [
            ("Rosa Alvarez", "Rosa Álvarez", "Directora Comercial", "Naviera del Atlántico S.A."),
            ("Viktor Volkov", "Viktor Volkov", "Jefe de Flota", "Naviera del Atlántico S.A."),
        ],
    ),
    "ru": (
        "Коллеги, добрый день!",
        "Направляю обновлённый график швартовки. Подтвердите, пожалуйста, окно.",
        "С уважением,",
        "baltlog.ru",
        [
            ("Игорь Петров", "Игорь Петров", "Начальник отдела логистики", "ООО «Балтийская Логистика»"),
            (
                "Anna Sokolova",
                "Анна Соколова",
                "Главный бухгалтер, Финансовый отдел",
                "ООО «Балтийская Логистика»\nг. Санкт-Петербург, ул. Портовая, д. 12",
            ),
        ],
    ),
    "zh": (
        "各位好，",
        "附件是修订后的泊位计划，请确认时间窗口是否合适。",
        "此致",
        "yuanhang-logistics.cn",
        [
            ("王伟", "王伟", "物流部经理", "上海远航物流有限公司"),
            ("Li Na", "李娜", "财务总监", "上海远航物流有限公司"),
        ],
    ),
    "ar": (
        "مرحباً بالجميع،",
        "مرفق جدول الرسو المعدل. يرجى تأكيد الموعد المناسب.",
        "مع خالص التحية،",
        "gulfshipping.ae",
        [
            ("عمر الفاروق", "عمر الفاروق", "مدير العمليات", "شركة الخليج للشحن"),
            ("Layla Hassan", "ليلى حسن", "مسؤولة الامتثال", "شركة الخليج للشحن"),
        ],
    ),
    "ja": (
        "皆様",
        "改訂版のバース計画を添付いたします。時間枠についてご確認ください。",
        "よろしくお願いいたします。",
        "tokai-kaiun.co.jp",
        [
            ("佐藤 恵子", "佐藤 恵子", "運航部 部長", "株式会社東海海運"),
            ("Kenji Tanaka", "田中 健二", "経理課 課長", "株式会社東海海運"),
        ],
    ),
}
EMAILS_PER_SENDER = 3
# One colleague per company who never signs (short replies): only the email domain ties them to it.
QUIET_SENDERS: dict[str, tuple[str, str]] = {
    "en": ("Omar Haddad", "Noted, thanks."),
    "de": ("Lars Nilsen", "Passt, danke."),
    "fr": ("Hana Petit", "Bien reçu, merci."),
    "es": ("Diego Ruiz", "Recibido, gracias."),
    "ru": ("Pavel Orlov", "Принято, спасибо."),
    "zh": ("Zhang Wei", "收到，谢谢。"),
    "ar": ("Karim Nasser", "تم الاستلام، شكراً."),
    "ja": ("Hiroshi Mori", "承知しました。"),
}
QUIET_EMAILS = 2
# Membership emails to one recipient: real memberships (welcome / renewal) and a promotion that is not one.
MEMBERSHIPS: list[tuple[str, str, str, str]] = [
    (
        "en",
        "Corvassin's Gym <welcome@corvassin.example>",
        "Welcome to Corvassin's Gym Larkhaven",
        "Hi Greg,\n\nWelcome to Corvassin's Gym Larkhaven! Your membership is now active and your member card is attached.\n"
        "Your home club: Corvassin's Gym Larkhaven, 4410 Quillfield Pike, Larkhaven, VA 22991.\n\nSee you soon,\nThe Corvassin's Gym Team",
    ),
    (
        "en",
        "Corvassin's Gym <offers@corvassin.example>",
        "First month free",
        "Hi Greg,\n\nJoin Corvassin's Gym today and get your first month free! Offer ends Sunday.\n"
        "Corvassin's Gym, 4410 Quillfield Pike, Larkhaven, VA 22991\nUnsubscribe",
    ),
    (
        "de",
        "TSV Hamburg <mitglieder@tsv-hamburg.de>",
        "Willkommen im Verein",
        "Hallo Greg,\n\nherzlich willkommen im TSV Hamburg von 1888 e.V.! Deine Mitgliedschaft ist ab sofort aktiv.\n"
        "Geschäftsstelle: TSV Hamburg von 1888 e.V., Sportallee 7, 22335 Hamburg\n\nSportliche Grüße\nDein Vorstand",
    ),
    (
        "ru",
        "Клуб «Нева» <club@neva-club.ru>",
        "Продление членства",
        "Здравствуйте, Ник!\n\nВаше членство в яхт-клубе «Нева» продлено на следующий год. Взнос получен.\n"
        "Адрес клуба: г. Санкт-Петербург, Морская наб., д. 9\n\nС уважением,\nПравление клуба",
    ),
]


def _signature(name: str, title: str, org: str, rng: random.Random) -> str:
    phone = f"+{rng.randint(1, 99)} {rng.randint(100, 999)} {rng.randint(1000, 9999)}"
    return f"{name}\n{title}\n{org}\n{phone}"


def main(out_dir: Path) -> None:
    """Write every sender's emails into `out_dir`."""
    rng = random.Random(11)
    out_dir.mkdir(parents=True, exist_ok=True)
    date = datetime(2025, 3, 3, 9, tzinfo=UTC)
    count = 0
    for lang, (greeting, body, sign_off, domain, senders) in SENDERS.items():
        for header_name, sig_name, title, org in senders:
            address = f"{header_name.split()[-1].lower()}{rng.randint(1, 99)}@{domain}"
            if not address.isascii():
                address = f"user{rng.randint(100, 999)}@{domain}"
            colleague = next(s for s in senders if s[0] != header_name)
            for i in range(EMAILS_PER_SENDER):
                text = f"{greeting}\n\n{body}\n\n{sign_off}\n\n{_signature(sig_name, title, org, rng)}\n"
                if i == 1:  # a reply quoting a colleague's signed message
                    text += (
                        f"\nOn Mon, 3 Mar 2025 at 09:00, {colleague[0]} <{domain}> wrote:\n"
                        + "\n".join(f"> {line}" for line in f"{body}\n\n{_signature(*colleague[1:], rng)}".splitlines())
                        + "\n"
                    )
                message = EmailMessage()
                message["From"] = formataddr((header_name, address))
                message["To"] = formataddr(("Ops Desk", f"ops@{domain}"))
                message["Subject"] = f"[{lang}] berth schedule {i + 1}"
                message["Date"] = format_datetime(date)
                message.set_content(text)
                date += timedelta(hours=rng.randint(2, 40))
                (out_dir / f"{lang}-{count:03d}.eml").write_bytes(bytes(message))
                count += 1
        quiet_name, reply = QUIET_SENDERS[lang]
        quiet_address = f"{quiet_name.split()[-1].lower()}@{domain}"
        for i in range(QUIET_EMAILS):
            message = EmailMessage()
            message["From"] = formataddr((quiet_name, quiet_address))
            message["To"] = formataddr(("Ops Desk", f"ops@{domain}"))
            message["Subject"] = f"[{lang}] re: berth schedule {i + 1}"
            message["Date"] = format_datetime(date)
            message.set_content(f"{reply}\n")
            date += timedelta(hours=rng.randint(2, 40))
            (out_dir / f"{lang}-{count:03d}.eml").write_bytes(bytes(message))
            count += 1
    for lang, sender, subject, text in MEMBERSHIPS:
        name, address = sender.rstrip(">").split(" <")
        message = EmailMessage()
        message["From"] = formataddr((name, address))
        message["To"] = formataddr(("Greg Wexley", "gwexley04@gmail.com"))
        message["Subject"] = subject
        message["Date"] = format_datetime(date)
        message.set_content(f"{text}\n")
        date += timedelta(hours=rng.randint(2, 40))
        (out_dir / f"{lang}-membership-{count:03d}.eml").write_bytes(bytes(message))
        count += 1
    print(f"Wrote {count} emails to {out_dir}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser())
