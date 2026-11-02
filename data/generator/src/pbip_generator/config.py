"""Static configuration for the generator: personas, merchants, names, banks.

All names, banks and merchants are fictional.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

# The dataset always ends at this instant so output is independent of wall-clock time.
DATA_END = datetime(2026, 10, 31, 18, 29, 59, tzinfo=UTC)  # 23:59:59 IST

AURORA_BANK_CODE = "AURA0000001"
EXTERNAL_BANKS = ["NOVA0001234", "ZEST0004567", "KIWI0007890", "ORBT0002345", "LUMA0003456"]


@dataclass(frozen=True)
class Spend:
    """A recurring spend pattern: `per_month` events of roughly `amount` rupees."""

    category: str
    merchant_code: str
    per_month: float
    amount_rupees: tuple[int, int]
    channel: str = "CARD"


@dataclass(frozen=True)
class Persona:
    code: str
    label: str
    weight: float
    age: tuple[int, int]
    income_rupees: tuple[int, int]
    income_kind: str  # SALARY | PENSION | IRREGULAR | ALLOWANCE
    employment: str
    account_type: str
    city_tiers: tuple[int, ...]
    rent_rupees: tuple[int, int] | None
    emi_rupees: tuple[int, int] | None
    sip_rupees: tuple[int, int] | None
    insurance_rupees: tuple[int, int] | None
    spends: tuple[Spend, ...]
    login_hours: tuple[int, int]  # usual active hours IST
    payees: tuple[int, int]
    payee_transfers_per_month: tuple[int, int]
    opening_months_income: tuple[float, float]
    product_affinity: dict[str, float] = field(default_factory=dict)
    risk_answer_bias: int = 0  # shifts risk-profile answers (−1 conservative … +1 aggressive)


_COMMON = (
    Spend("Groceries", "5411", 8, (400, 2500), "UPI"),
    Spend("Utilities", "4900", 1, (900, 3500), "UPI"),
    Spend("Utilities", "4814", 1, (299, 999), "UPI"),
    Spend("Health", "5912", 0.8, (150, 1800), "UPI"),
    Spend("Cash", "", 0.6, (1000, 5000), "ATM"),
)

PERSONAS: dict[str, Persona] = {
    p.code: p
    for p in [
        Persona(
            "young_pro",
            "Salaried young professional (metro)",
            0.26,
            (23, 34),
            (55_000, 1_50_000),
            "SALARY",
            "SALARIED",
            "SALARY",
            (1,),
            (15_000, 35_000),
            None,
            (2_000, 10_000),
            (800, 2_000),
            (
                *_COMMON,
                Spend("Dining", "5812", 7, (250, 2200)),
                Spend("Dining", "5814", 4, (150, 600), "UPI"),
                Spend("Shopping", "5651", 2.5, (800, 6000)),
                Spend("Shopping", "5732", 0.4, (2_000, 25_000)),
                Spend("Travel", "4121", 6, (120, 700), "UPI"),
                Spend("Travel", "4511", 0.3, (3_500, 14_000)),
                Spend("Entertainment", "7832", 1.5, (300, 1200)),
                Spend("Entertainment", "7841", 1, (199, 649)),
            ),
            (9, 23),
            (3, 8),
            (3, 9),
            (1.0, 3.0),
            {"INVESTMENT": 0.6, "LOAN": 0.35, "SAVINGS": 0.3, "INSURANCE": 0.35},
            1,
        ),
        Persona(
            "family",
            "Salaried family (tier-2)",
            0.24,
            (32, 50),
            (40_000, 95_000),
            "SALARY",
            "SALARIED",
            "SALARY",
            (2,),
            None,
            (8_000, 28_000),
            (1_000, 5_000),
            (1_500, 4_000),
            (
                *_COMMON,
                Spend("Groceries", "5422", 4, (300, 1500), "UPI"),
                Spend("Dining", "5812", 2, (300, 1800)),
                Spend("Shopping", "5311", 2, (700, 5000)),
                Spend("Fuel", "5541", 3, (800, 3000)),
                Spend("Education", "8211", 0.33, (5_000, 25_000), "UPI"),
                Spend("Entertainment", "7832", 0.6, (400, 1500)),
            ),
            (7, 22),
            (3, 7),
            (3, 7),
            (0.8, 2.5),
            {"LOAN": 0.55, "INSURANCE": 0.5, "SAVINGS": 0.35, "INVESTMENT": 0.3},
            0,
        ),
        Persona(
            "student",
            "Student",
            0.12,
            (18, 23),
            (6_000, 18_000),
            "ALLOWANCE",
            "STUDENT",
            "SAVINGS",
            (1, 2),
            None,
            None,
            None,
            None,
            (
                Spend("Dining", "5814", 8, (80, 450), "UPI"),
                Spend("Groceries", "5499", 3, (100, 600), "UPI"),
                Spend("Entertainment", "7841", 1, (99, 499)),
                Spend("Shopping", "5942", 0.8, (200, 1500)),
                Spend("Travel", "4121", 5, (60, 300), "UPI"),
                Spend("Education", "8299", 0.3, (500, 4000), "UPI"),
            ),
            (10, 25),
            (2, 4),
            (2, 4),
            (0.3, 1.2),
            {"SAVINGS": 0.4, "LOAN": 0.15, "INVESTMENT": 0.2, "INSURANCE": 0.05},
            0,
        ),
        Persona(
            "trader",
            "Small trader (irregular income)",
            0.14,
            (28, 58),
            (30_000, 1_60_000),
            "IRREGULAR",
            "SELF_EMPLOYED",
            "CURRENT",
            (2, 3),
            (8_000, 20_000),
            (5_000, 15_000),
            None,
            (1_000, 3_000),
            (
                *_COMMON,
                Spend("Fuel", "5542", 4, (500, 3500)),
                Spend("Shopping", "5999", 3, (1_000, 12_000), "UPI"),
                Spend("Dining", "5812", 2, (200, 1200), "UPI"),
            ),
            (6, 22),
            (4, 9),
            (4, 11),
            (0.5, 2.0),
            {"LOAN": 0.4, "SAVINGS": 0.45, "INSURANCE": 0.3, "INVESTMENT": 0.2},
            0,
        ),
        Persona(
            "retiree",
            "Retiree (pension, FDs)",
            0.12,
            (60, 78),
            (25_000, 65_000),
            "PENSION",
            "RETIRED",
            "SAVINGS",
            (1, 2, 3),
            None,
            None,
            None,
            (2_500, 6_000),
            (
                *_COMMON,
                Spend("Health", "8011", 1, (500, 3000)),
                Spend("Health", "8062", 0.15, (3_000, 25_000)),
                Spend("Groceries", "5422", 3, (200, 1200)),
                Spend("Travel", "4111", 0.4, (500, 3000)),
            ),
            (7, 20),
            (2, 5),
            (2, 4),
            (4.0, 12.0),
            {"SAVINGS": 0.6, "INVESTMENT": 0.45, "INSURANCE": 0.35, "LOAN": 0.03},
            -1,
        ),
        Persona(
            "high_earner",
            "High earner / investor",
            0.12,
            (30, 55),
            (2_50_000, 6_00_000),
            "SALARY",
            "SALARIED",
            "SALARY",
            (1,),
            (40_000, 1_20_000),
            (20_000, 80_000),
            (15_000, 60_000),
            (3_000, 9_000),
            (
                *_COMMON,
                Spend("Dining", "5812", 6, (800, 6000)),
                Spend("Shopping", "5651", 3, (2_000, 20_000)),
                Spend("Travel", "4511", 1, (6_000, 40_000)),
                Spend("Travel", "7011", 0.6, (5_000, 30_000)),
                Spend("Entertainment", "7922", 0.6, (1_000, 6000)),
            ),
            (8, 23),
            (4, 9),
            (4, 10),
            (2.0, 6.0),
            {"INVESTMENT": 0.75, "SAVINGS": 0.4, "INSURANCE": 0.45, "LOAN": 0.25},
            1,
        ),
    ]
}

MERCHANTS: dict[str, list[str]] = {
    "5411": ["FreshCart", "Daily Basket", "GreenLeaf Mart"],
    "5499": ["Corner Kirana", "QuickPick"],
    "5422": ["Sabzi Wala", "Farm2Door"],
    "5812": ["Spice Route Kitchen", "Tandoor House", "The Curry Leaf", "Coastal Grill"],
    "5813": ["Monsoon Lounge"],
    "5814": ["Chai Point Express", "Dosa Corner", "Snackbox"],
    "5311": ["MegaMart Stores"],
    "5651": ["Thread & Loom", "UrbanWear"],
    "5732": ["CircuitCity Electronics"],
    "5942": ["Page Turner Books"],
    "5999": ["Bazaar Wholesale"],
    "4511": ["SkyWings Air", "Indigo Kite Airlines"],
    "4111": ["RailYatra"],
    "4121": ["ZipRide Cabs", "AutoGo"],
    "7011": ["Lotus Stay Hotels"],
    "4722": ["Wanderlust Travels"],
    "5541": ["FuelPoint", "Highway Petro"],
    "5542": ["FuelPoint Auto"],
    "4900": ["City Power & Water"],
    "4814": ["TelNet Mobile", "FiberLink Broadband"],
    "4899": ["SkyDish TV"],
    "6513": ["Landlord (rent)"],
    "6012": ["Aurora Loan EMI"],
    "6300": ["Shield Life Insurance", "CarePlus Health Insurance"],
    "6211": ["Aurora Mutual Fund SIP"],
    "7832": ["Silver Screen Cinemas"],
    "7841": ["StreamBox", "TuneWave"],
    "7922": ["LiveStage Tickets"],
    "7995": ["FunZone"],
    "5912": ["WellCare Pharmacy", "MediQuick"],
    "8011": ["City Clinic"],
    "8062": ["Sunrise Hospital"],
    "8211": ["Bright Minds School"],
    "8220": ["Northfield University"],
    "8299": ["SkillUp Academy"],
}

FIRST_NAMES = [
    "Aarav",
    "Vivaan",
    "Aditya",
    "Vihaan",
    "Arjun",
    "Sai",
    "Reyansh",
    "Ayaan",
    "Krishna",
    "Ishaan",
    "Ananya",
    "Diya",
    "Saanvi",
    "Aadhya",
    "Kavya",
    "Isha",
    "Meera",
    "Riya",
    "Nisha",
    "Pooja",
    "Rohan",
    "Karan",
    "Nikhil",
    "Sanjay",
    "Deepak",
    "Anil",
    "Suresh",
    "Ravi",
    "Manoj",
    "Kiran",
    "Lakshmi",
    "Sunita",
    "Geeta",
    "Shreya",
    "Neha",
    "Divya",
    "Swati",
    "Tanvi",
    "Pallavi",
    "Asha",
    "Farhan",
    "Imran",
    "Zoya",
    "Sara",
    "Joseph",
    "Maria",
    "Gurpreet",
    "Harleen",
    "Tenzin",
    "Lalit",
]
LAST_NAMES = [
    "Sharma",
    "Verma",
    "Iyer",
    "Nair",
    "Rao",
    "Mehta",
    "Singh",
    "Gupta",
    "Reddy",
    "Patel",
    "Menon",
    "Pillai",
    "Kulkarni",
    "Deshpande",
    "Joshi",
    "Chatterjee",
    "Banerjee",
    "Das",
    "Bose",
    "Khan",
    "Fernandes",
    "D'Souza",
    "Gill",
    "Sandhu",
    "Bhat",
    "Hegde",
    "Shetty",
    "Mishra",
    "Pandey",
    "Agarwal",
    "Kapoor",
    "Malhotra",
    "Saxena",
    "Chauhan",
    "Thakur",
    "Naidu",
    "Krishnan",
    "Varghese",
]

CITIES: dict[int, list[tuple[str, float, float]]] = {
    1: [
        ("Mumbai", 19.08, 72.88),
        ("Bengaluru", 12.97, 77.59),
        ("Delhi", 28.61, 77.21),
        ("Hyderabad", 17.39, 78.49),
        ("Chennai", 13.08, 80.27),
        ("Pune", 18.52, 73.86),
    ],
    2: [
        ("Jaipur", 26.91, 75.79),
        ("Lucknow", 26.85, 80.95),
        ("Indore", 22.72, 75.86),
        ("Kochi", 9.93, 76.27),
        ("Nagpur", 21.15, 79.09),
        ("Coimbatore", 11.02, 76.96),
    ],
    3: [
        ("Mysuru", 12.30, 76.64),
        ("Nashik", 20.00, 73.79),
        ("Udaipur", 24.59, 73.71),
        ("Thrissur", 10.53, 76.21),
    ],
}
FRAUD_CITIES = [("Kolkata", 22.57, 88.36), ("Guwahati", 26.14, 91.74), ("Patna", 25.59, 85.14)]

# The six named demo customers (SPEC 26) are always the first six customers.
DEMO_CUSTOMERS = [
    ("asha.verma", "Asha", "Verma", "young_pro"),
    ("rahul.mehta", "Rahul", "Mehta", "family"),
    ("meera.iyer", "Meera", "Iyer", "retiree"),
    ("vikram.singh", "Vikram", "Singh", "young_pro"),
    ("priya.nair", "Priya", "Nair", "family"),
    ("arjun.rao", "Arjun", "Rao", "student"),
]
DEMO_FRAUD_EXCLUDED = {
    "asha.verma",
    "rahul.mehta",
    "meera.iyer",
    "arjun.rao",
    "vikram.singh",
    "priya.nair",
}

PRODUCT_CODES: dict[str, list[str]] = {
    "LOAN": ["LN-PERSONAL", "LN-HOME", "LN-CAR", "LN-EDU"],
    "INVESTMENT": [
        "FD-1Y",
        "FD-3Y",
        "FD-5Y",
        "RD-1Y",
        "MF-LIQUID",
        "MF-DEBT",
        "MF-HYBRID",
        "MF-INDEX",
        "MF-ELSS",
        "GOV-BOND",
    ],
    "SAVINGS": ["SV-HIGHYIELD", "SV-SWEEP"],
    "INSURANCE": ["INS-TERM", "INS-HEALTH"],
}
