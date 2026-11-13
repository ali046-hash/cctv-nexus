"""Master lookup data extracted from the source Excel files."""

SUBJECTS = [
    "Bet Error", "Black List", "Cage Over", "Cage Short", "Call Bet Error",
    "Call Bet Error&Over Back", "Call Bet Error&Under Payment", "Cheat",
    "Come Bet Error& Over Payment", "Complimentary", "Count Error",
    "Discount Error", "Discount error& Out Of Procedure", "Discount Thieft",
    "Don't Pay Winning Bet", "Don't Take Loosing Bet", "Drop Error",
    "Drop Error & Over Change", "Drop Error & Under Change",
    "Drop&Discount Error", "Faulty Card", "Forget Take Loosing Bet",
    "Hygiene", "Incident Report", "Information", "Late Bet",
    "Late Bet&Over Payment", "Marker Error", "Missdeal", "Money Change Error",
    "Out Of Procedure", "Out Of Rule", "Over Back",
    "Over Back & Under Payment", "Over Back& İncident", "Over Cash Out",
    "Over Change", "Over Payment", "Over Payment & Incident",
    "Over Payment & Under Payment", "Over Take Loosing Bet",
    "Over The Maximum", "Over The Maximum & Over Back",
    "Over The Maximum & Over Payment", "Over The Maximum & Under Back",
    "Over The Maximum & Under Payment", "Pay Loosing Bet",
    "Pay Stand Off Bet", "Payout Error", "Place Bet Error",
    "Place Bet Error&Over Back", "Procedure Incident", "Promotion",
    "Short Spin", "Suspicious", "Sweep Away", "Sweeping Error",
    "Table Closing Error", "Table Opening Error", "Take Stand Off Bet",
    "Take Winning Bet", "Theft", "Under Back", "Under Back & Over Payment",
    "Under Cash Out", "Under Change", "Under Payment",
    "Under Payment & Incident", "Under Take Loosing Bet", "Win - Loss Error",
]

CORRECT_OPTIONS = ["Yes", "No"]

SURVEILLANCE_TEAM = [
    "SEVDA HANÇER", "E.S.", "ÖO.R", "S.T.", "CCTV", "A.Ö", "T.N.",
    "Ü.U", "F.I.", "D.P", "Z.Ç.", "A.A.", "I.K.", "I.R", "D.HV", "N.Y.",
]

# ---------------- BLACKLIST (from BLACKLIST FORMU MASTER.xlsx) ----------------

BLACKLIST_SUBJECTS = [
    "Black List", "Cage Over", "Cage Short", "Call Bets Error", "Cheat",
    "Complimantry", "Count Error", "Discount Thieft", "Drop Error",
    "Faulty Card", "Forget Take Loosing Bet", "Hygiene", "Incident Report",
    "Information", "Late Bet", "Marker Error", "Missdeal", "Out Of Procedure",
    "Over Back", "Over Back & Under Payment", "Over Cash Out", "Over Change",
    "Over Payment", "Over Payment & Incident", "Over Payment & Under Payment",
    "Over The Maximum", "Over The Maximum & Over Back",
    "Over The Maximum & Over Payment", "Over The Maximum & Under Back",
    "Over The Maximum & Under Payment", "Pay Loosing Bet", "Pay Stand Off Bet",
    "Payout Error", "Procedure Incident", "Promotion", "Short Spin",
    "Suspicious", "Sweep Away", "Sweeping Error", "Table Closing Error",
    "Table Opening Error", "Take Winning Bet", "Theft", "Under Back",
    "Under Back & Over Payment", "Under Cash Out", "Under Change",
    "Under Payment", "Under Payment & Incident", "Win - Loss Error",
]

BLACKLIST_KARAR = [
    "CASİNO BLACKLİST", "CARD GAME BLACKLİST", "LİVE GAME BLACKLİST",
    "DİSCOUNT BLACKLİST", "GAME BLACKLİST", "ONLİNE CASİNO BLACKLİST",
    "ONLİNE SLOT BLACKLİST", "SLOT BLACKLİST", "TESİS BLACKLİST",
    "THEFT", "ONAY BEKLEMEDE",
]

BLACKLIST_LOCATIONS = [
    "C.İ.B.", "FLOOR LG", "FLOOR SLOT", "ONLİNE LG", "ONLİNE SLOT",
    "RACE&SPORT", "F&B - RESTAURANT", "CASİNO RESEPSİYON", "OTEL",
    "OTEL BELLA MARİNE", "TESİS",
]

MANAGERS = [
    "GAMZE NURLU", "VİLDAN SEZER", "TOLGA NALÇACI", "ASLI HACIOĞLU",
    "DİLEK YENEN", "İPEK BAHAR", "UMUT COŞKUN", "PINAR KALKAN",
    "TOLGA DİNÇER", "FERHAT MEMİŞ",
]

PIT_BOSSES = [
    "CANSU ERSOY", "LARA YENEN", "BATUHAN TAŞKIN", "BERK ORAL",
    "GAMZE KALKAN", "MİNE HAKSEVER", "SEVDA ULUTAŞ", "TUĞÇE EREN",
    "MİNE DURSUN",
]

DEALERS = [
    "PINAR MUTLU", "GAMZE PAMUK", "RÜZGAR NALÇACI",
    "FERHAT SEZER", "AYLA TURGUT", "UMUT OZAN",
    "UĞUR CEYLAN", "CEREN BAHAR", "UĞUR VAROL",
    "RABİA SEZER", "TUĞÇE FİDAN", "OĞUZ EĞİLMEZ",
    "NAZLI AKBAŞ", "ZAFER MERCAN", "KADİR OZAN",
    "RABİA TAŞKIN", "PINAR NACAR", "İREM UÇAR",
    "TUĞÇE ERSOY", "CEREN GÖKALP", "MİNE EREN",
    "YAĞMUR CEYLAN", "TOLGA FİDAN", "ULAŞ ULUTAŞ", "ASLI CEYLAN",
    "ULAŞ UÇAR", "BERK FİDAN", "CİHAN DİNÇER", "JALE ALTUN",
    "CANSU SEZER", "SELİN DEMİRTAŞ", "NİL AKDENİZ",
    "ÇAĞLA EĞİLMEZ", "CİHAN ÖZEL", "PELİN MERCAN", "EGE HACIOĞLU",
    "BERK ÖZEL", "YAĞMUR NURLU", "IŞIL HAKSEVER", "DİLEK PAMUK",
    "RÜZGAR DURSUN", "NİHAN ÇETİN", "OĞUZ HACIOĞLU",
    "ZAFER OZAN", "AYLA BAYSAL", "PELİN NURLU",
    "İREM GÖKALP", "SEVDA CEYLAN", "NAZLI ZEYBEK",
    "KADİR COŞKUN", "BATUHAN HANÇER", "ASLI BAHAR", "BERK PEKEL",
    "SELİN ÖZEL", "CEREN AKDENİZ", "CANSU YENEN",
    "BUSE GÖKALP", "ULAŞ PEKEL", "TUĞÇE PEKEL",
    "FURKAN EREN", "ÇAĞLA ERGÜN", "LARA ALTUN",
    "UĞUR ORAL", "CEREN ORAL", "İPEK HACIOĞLU",
    "IŞIL LATİFOĞLU", "UMUT TAŞKIN", "ÇAĞLA DAĞLI", "PELİN KOCABAŞ",
    "DİLEK CEYLAN", "İPEK DAĞLI", "FURKAN AKDENİZ", "CANSU EĞİLMEZ",
    "SEVDA DEMİRTAŞ", "NİL MERCAN", "ÇAĞLA HACIOĞLU",
    "AKIN NACAR", "JALE UÇAR", "AYLA CANPOLAT", "OĞUZ BALCI",
    "TUĞÇE EĞİLMEZ", "UMUT KOCABAŞ", "TUĞÇE BAHAR", "KEREM NALÇACI",
    "ÇAĞLA ÖZEL", "AKIN ÖZEL", "BERK MUTLU", "CİHAN ERGÜN",
    "BATUHAN ÇETİN", "VEYSEL NALÇACI", "SELİN CANPOLAT", "KIVANÇ ZEYBEK",
    "AYLA NALÇACI", "ZAFER SEZER", "DORUK DEMİRTAŞ",
    "NAZLI CANPOLAT", "LALE GÖKALP", "TOLGA CEYLAN",
    "LALE ALTUN", "GAMZE AKDENİZ", "CEREN ÇETİN",
    "PELİN SEZER", "İPEK NALÇACI", "LALE DAĞLI",
    "RABİA KOCABAŞ", "RÜZGAR HAKSEVER", "BATUHAN ZEYBEK", "LARA SEZER",
    "KIVANÇ HACIOĞLU", "YAĞMUR ERGÜN", "NAZLI CEYLAN",
    "KIVANÇ AKDENİZ", "PINAR KOCABAŞ",
]

# Game tables: prefix -> (label, count)
GAMES = [
    {"code": "AR", "name": "Roulette", "tables": 18},
    {"code": "BJ", "name": "Black Jack", "tables": 12},
    {"code": "CP", "name": "Carabian Poker", "tables": 6},
    {"code": "CR", "name": "Craps", "tables": 6},
    {"code": "DP", "name": "Double Pay", "tables": 6},
    {"code": "PB", "name": "Punto Banco", "tables": 6},
    {"code": "RP", "name": "Russian Poker", "tables": 18},
    {"code": "SP", "name": "Super Poker", "tables": 6},
    {"code": "TP", "name": "Trio Poker", "tables": 6},
    {"code": "UTH", "name": "Ultra Texas Holdem", "tables": 6},
]

# Plaque (chip) denominations — per Excel AR sheet C10:C20 (11 values)
PLAQUE_DENOMS = [1000000, 250000, 100000, 50000, 10000, 5000, 1000, 500, 100, 50, 25]
# Cash bill denominations per Excel AR sheet
CASH_USD_DENOMS = [100, 50, 20, 10, 5, 1]
CASH_EUR_DENOMS = [500, 200, 100, 50, 20, 10, 5]
CASH_TRY_DENOMS = [200, 100, 50, 20, 10, 5]
CASH_GBP_DENOMS = [50, 20, 10, 5]

# Tip cage / box locations for chips collected at non-table points
TIP_BOXES = [
    "Live Game Cage", "Slot Cage", "Bar", "Reception",
    "Race & Sport's", "Cash Texas", "Extra 1", "Extra 2",
]

# Common locations used by Incident reports (free text but suggestions)
INCIDENT_LOCATIONS = [
    "AR-1", "AR-2", "AR-3", "AR-4", "AR-5", "AR-6", "AR-7", "AR-8",
    "BJ-1", "BJ-2", "BJ-3", "BJ-4", "BJ-5", "BJ-6", "BJ-7", "BJ-8",
    "CP-1", "CP-2", "CP-3", "CP-4",
    "CR-1", "CR-2",
    "DP-1", "DP-2", "DP-3", "DP-4",
    "PB-1", "PB-2", "PB-3", "PB-4", "PB-5", "PB-6",
    "RP-1", "RP-2", "RP-3", "RP-4", "RP-5", "RP-6", "RP-7", "RP-8",
    "SP-1", "SP-2", "SP-3", "SP-4",
    "TP-1", "TP-2", "TP-3", "TP-4",
    "UTH-1", "UTH-2", "UTH-3", "UTH-4", "UTH-5",
    "CAGE", "SLOT CAGE", "LG CAGE", "STAFF", "SLOT",
    "MANAGEMENT OFFICE", "PK-1", "PK-8",
]

ROLES_INCIDENT = [
    "Manager", "Pitboss", "Inspector", "Dealer", "Head Cashier",
    "Cashier", "Cage Asst Manager", "Cage Ass.Mng", "Slot Manager",
    "Top Attendant", "Dealer İnspector", "Asst.Cage Manager", "Guest",
]
