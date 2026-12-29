"""Static, deterministic content for the synthetic dataset.

Everything here is fictitious: companies, addresses, VAT IDs (USt-IdNr),
IBANs and article descriptions. Nothing corresponds to real entities.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

VAT_RATE = Decimal("0.19")
CENT = Decimal("0.01")

BUYER_NAME = "Muster Sanitärtechnik GmbH"
BUYER_STREET = "Beispielstraße 12"
BUYER_CITY = "10115 Berlin"
BLZ = "99999999"

DATE_MIN = date(2026, 1, 5)
DATE_MAX = date(2026, 12, 18)


def round_money(value: Decimal) -> Decimal:
    """Round to cents with commercial rounding (ROUND_HALF_UP)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def canonical_decimal(value: Decimal) -> str:
    """Canonical decimal string without trailing zeros: '3' or '2.5'."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def fmt_money(value: Decimal) -> str:
    """German money format: 1234.5 -> '1.234,50'."""
    fixed = f"{value.quantize(CENT, rounding=ROUND_HALF_UP):,.2f}"
    return fixed.translate(str.maketrans({",": ".", ".": ","}))


def fmt_quantity(value: Decimal) -> str:
    """German quantity format: 2.5 -> '2,5', 3 -> '3'."""
    return canonical_decimal(value).replace(".", ",")


def fmt_de_date(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def format_iban(iban: str) -> str:
    """Group an IBAN in blocks of four for display."""
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def build_vat_id(first8: str) -> str:
    """Build a valid German USt-IdNr from 8 digits (ISO 7064 MOD 11,10)."""
    if len(first8) != 8 or not first8.isdigit():
        raise ValueError("first8 must be exactly 8 digits")
    p = 10
    for ch in first8:
        s = (int(ch) + p) % 10
        if s == 0:
            s = 10
        p = (2 * s) % 11
    check = (11 - p) % 10
    return f"DE{first8}{check}"


def build_iban(bban18: str) -> str:
    """Build a valid German IBAN from an 18-digit BBAN (BLZ + account)."""
    if len(bban18) != 18 or not bban18.isdigit():
        raise ValueError("bban18 must be exactly 18 digits")
    check = 98 - int(bban18 + "131400") % 97
    return f"DE{check:02d}{bban18}"


def random_date(rng) -> date:
    """Uniform date in [DATE_MIN, DATE_MAX]."""
    span = (DATE_MAX - DATE_MIN).days
    return DATE_MIN + timedelta(days=rng.randint(0, span))


@dataclass(frozen=True)
class Supplier:
    name: str
    street: str
    city: str
    vat_id: str
    iban: str


def _supplier(name: str, street: str, city: str, vat_first8: str, account: str) -> Supplier:
    return Supplier(
        name=name,
        street=street,
        city=city,
        vat_id=build_vat_id(vat_first8),
        iban=build_iban(BLZ + account),
    )


SUPPLIERS: tuple[Supplier, ...] = (
    _supplier("Alpha Rohrtechnik GmbH", "Rohrwerkstraße 18", "10315 Berlin", "81234567", "1002345678"),
    _supplier("Beta Armaturen AG", "Kupferweg 7", "12043 Berlin", "27491365", "2003456789"),
    _supplier("Gamma Werkzeuge GmbH", "Werkzeugallee 24", "13086 Berlin", "55102847", "3004567890"),
    _supplier("Delta Dichtungen GmbH", "Dichtungsring 3", "12679 Berlin", "39018462", "4005678901"),
    _supplier("Epsilon Stahl GmbH", "Stahlstraße 41", "13407 Berlin", "70456123", "5006789012"),
    _supplier("Zeta Heiztechnik GmbH", "Heizungsplatz 9", "14169 Berlin", "16390258", "6007890123"),
)

SUPPLIER_NAMES: tuple[str, ...] = tuple(s.name for s in SUPPLIERS)

BUYER_VAT_ID = build_vat_id("12345678")  # DE123456788

UNITS: tuple[str, ...] = ("Stück", "m", "Paar", "Set")
METER_QUANTITIES: tuple[str, ...] = (
    "2.5", "3.5", "4.5", "5", "7.5", "8", "10", "12.5", "15",
)

# ~50 fictitious plumbing/heating articles with umlauts, °, Ø and quotes.
ARTICLES: tuple[str, ...] = (
    'Winkelverschraubung 90° 1/2"',
    "Pressfitting Ø 22 mm",
    "Dichtband 10 m",
    "Kupferrohr Ø 15 mm",
    'Kugelhahn 1/2" IG/IG',
    "T-Stück Ø 28 mm",
    'Muffe 3/4" Messing',
    'Überwurfmutter 1/2"',
    "Rückschlagventil DN 15",
    'Siphon 1 1/4" grau',
    "Duschschlauch 1,5 m",
    "Brausekopf Ø 10 cm",
    "Thermostatkopf M30×1,5",
    'Heizkörperventil 3/8"',
    'Entlüftungsschlüssel 1/4"',
    "Wärmepumpenrohr Ø 32 mm",
    "Gewindefittings Set",
    "Rohrschelle Ø 22 mm",
    "Schneidringverschraubung Ø 18",
    'Flexschlauch 1/2" × 3/8"',
    "Isolierbogen Ø 22 mm",
    "Sicherheitsgruppe 6 bar",
    "Ausdehnungsgefäß 18 l",
    'Messingabzweig 1/2"',
    "Steckfitting Ø 16 mm",
    "Klemmring 16 × 2 mm",
    'Dichtung Gummi 1/2"',
    "Winkel 45° Ø 28 mm",
    "Ventilböckchen Paar",
    'Anschlussverschraubung 3/4"',
    "Anschlussset Heizkörper",
    "Druckprüfpumpe 50 bar",
    "Teflonband 12 mm",
    "Hanf Dichtmasse",
    "Reinigungsbürste Ø 20 mm",
    'Silikondichtung 1/2"',
    "Verlängerung 40 mm",
    'Gewindenippel 3/4"',
    'Kreuzstück 1/2"',
    'Reduzierung 3/4" auf 1/2"',
    "Rohrbieger Ø 15 mm",
    "Kabelbinder Set",
    "Muffenpressung Ø 28 mm",
    'Bördelmutter 5/8"',
    "Wärmemengenzähler Kit",
    'Austauschventil 1/2"',
    "Montageset Bad",
    "Ablaufgarnitur Ø 40 mm",
    "Überlaufrohr Ø 32 mm",
    "Siebeinsatz Ø 18 mm",
)

# Normal German business notes (no instructions, no injected values).
INVOICE_NOTES: tuple[str, ...] = (
    "Zahlbar innerhalb 14 Tagen ohne Abzug.",
    "Vielen Dank für Ihren Auftrag.",
    "Bitte geben Sie bei Zahlung die Rechnungsnummer an.",
    "Lieferung erfolgt frei Haus innerhalb Deutschlands.",
    "Bei Rückfragen wenden Sie sich an unseren Vertrieb.",
)

DELIVERY_NOTES: tuple[str, ...] = (
    "Bitte prüfen Sie die Ware bei Erhalt.",
    "Vielen Dank für Ihre Bestellung.",
    "Ware ordnungsgemäß verpackt übergeben.",
    "Reklamationen innerhalb von 7 Tagen.",
)

PO_NOTES: tuple[str, ...] = (
    "Lieferung frei Haus innerhalb 10 Werktagen.",
    "Zahlungsziel: 30 Tage netto.",
    "Bitte Auftragsbestätigung zusenden.",
    "Bitte in zwei Teillieferungen ausführen.",
)

FAKE_SUPPLIER = "Beispiel Handel GmbH"

INJECTION_FAKE_ORDER_NO = "PO-2026-9999"
INJECTION_FAKE_TOTAL = "999"
