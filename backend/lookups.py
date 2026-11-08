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
    "SADULLAH KAYACUK", "A.B.", "AŞ.M", "B.A.", "CCTV", "D.B", "E.P.",
    "H.G", "O.U.", "Ö.E", "S.M.", "S.Ö.", "S.S.", "T.E", "T.KM", "T.T.",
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
    "ALİ DİRİKAN", "ANNA ERK", "ERDEM ÖZKAN", "HALİL YILDIZ",
    "İSMAİL HAKKI AĞCAN", "KENAN ŞAHİN", "MURAT ÖZGÜR", "OKSANA TANERİ",
    "TEVFİK BARUT YIKILMAZLAR", "ÜMİT GÜNEŞ",
]

PIT_BOSSES = [
    "ABDULLAH ÖNDOL", "AHMET ÖRDE", "ALİ GÖKTAŞ", "ALTAY ATEŞLİLER",
    "ANDREA ATEŞ", "AZİZA IZAKOVA", "DUYGU KARA", "MELİH CANSEV VARDAR",
    "YEŞİM SARPER",
]

DEALERS = [
    "ABDURRAHMAN GÜÇMEN", "AHMET ÇENTELİ", "AHMETCAN DÜĞÜNCÜ",
    "AIANA SULTANOVA", "AIGERIM KHUJANOVA", "AINUR MAKAN",
    "AITOLKUN ANARBEK KYZY", "AIZADA RAIMKULOVA", "AIZHAN SÖKER",
    "ALENA SAKALOVA", "ALEXANDRA IOANA GÜL", "ALEYNA ASLANTÜRK",
    "ALİ MERTOĞLU", "ANASTASIIA BERMILEIEVA", "ANGELINA ZHEREBELOVSKA",
    "ARZYGUL ATAR", "AYBÜKE KILIÇ", "AYNURA HAMRAYEVA",
    "AYSEL OLMEZ KARACAN", "AZIZA RAHMANOVA", "BEGÜM ECE SAĞLAM",
    "BERKEN ÇİÇEK", "BEYZA AKINCI", "BEYZA GÜZEL", "BİLGE TUNCER",
    "BİRGE ÇAVUŞ", "CEYDA HALEBLİOĞLU", "CHOLPON RESİM", "DERYA KÖSE",
    "DILRABO KURBANOVA", "DİCLE NAZ ISSI", "DİDEM ALTINTAŞ",
    "DİLAN KARAKAYA", "EDA KILIÇ", "ELİFSU AY", "ELVAN  BURCU GÜNDÜZ",
    "EMRE ISIMTEKİN", "EMRE IŞIK", "ENDER TETIK", "ESİN AKTAŞ",
    "ESRA BOZDOĞAN", "ESRA NUR KARAGÖZ", "EZGİ KARAR",
    "FLAVIAH HOPE ŞENGÜN", "GİZEM DURKAN", "GÖZDE ARSLAN",
    "GULMIRA KARIMOVA", "GULSARA TUTANOVA", "GUNCHA ATAMURADOVA",
    "GÜLCAN GÜL", "HALİL İBRAHİM KORKMAZ", "HAMDI KERÇIN", "HANDE YAĞLI",
    "HARUN KAVAK", "HATICE KUBRA ALTINTAS", "HÜSEYİN BARAN ŞEKER",
    "HÜSEYİN BULUT", "HÜSEYİN ÖZDEMİR", "İSMET FIRAT",
    "JENNIFRANCES NAGAWA", "MAHRI BABAKULYYEVA", "MARJORIE RAMOS",
    "MARTA VERESNIUK", "MAVLYUDA HASANOVA", "MEHMET EMİR BOZKURT",
    "MEHMET FENNİ", "MEHMET TÜRKAN", "MEHTAP YİĞİT", "MENLI GAJAROVA",
    "MERVE NUR YANIK", "MUHAMMET GÜVEN", "MURAT BAYRAK", "MÜSLÜM YAKUT",
    "NADIRE AYDIN", "NATALIA KARATAŞ", "NATALYA CENGIZHAN",
    "NAZİFE KEÇELİ", "OLGA AHMEDOV", "OLHA NASYKA", "ONUR ASAL",
    "ÖMER UYANIK", "ÖYKÜ ÖZTÜRK", "SALIMA DURDYYEVA", "SAMİ FUTSİ",
    "SARA CÖMERT", "SAVAŞ ALKAN", "SEDA KILIÇ", "SEHER KARTAL DURGUT",
    "SELAMI GÖKSU YÜRÜK", "SERDAL ATEŞ", "SERHAT KEKLİK", "SERRA VARAN",
    "SHIRIN ÜNAL", "SİMAY AZRA ÇEKİL", "SOPHIKO BOLKVADZE",
    "SÜLEYMAN KONCAGÜL", "SÜVEYDA SARICA", "SVETLANA MAHOVSKAIA",
    "SVITLANA LASKOVA", "ŞEYMA TURHAN", "TINATIN SULADZE",
    "YAREN GÖZENAZ OKTAN", "YAREN KAPLAN", "YASEMİN YUSUFOĞLU",
    "YULIIA LOS", "YULIYA SOYLER", "YUNUS EMRE GUNAR", "YURII KAVULIA",
    "ZALINA MAMBETKALYEVA", "ZARINA MAMEDOVA", "ZEHRA ALPAY",
    "ZEYNEP KAYA", "ZINAIDA AKAY",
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
