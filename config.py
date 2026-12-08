"""Réglages du sniper Vinted. Modifie ce fichier pour ajuster tes recherches."""

MAX_PRICE = 30.0            # prix max en €
MIN_PRICE = 3.0             # ignore les annonces bidon à 1 €
MAX_AGE_MIN = 45            # n'alerte que sur les annonces postées il y a moins de X min
MAX_ALERTS_PER_RUN = 15     # anti-flood Telegram par cycle
ALLOW_UNKNOWN_SIZE = False  # False = on ignore les annonces sans taille

# États Vinted : 6 neuf avec étiquette, 1 neuf sans étiquette, 2 très bon, 3 bon
STATUS_IDS = "6,1,2,3"

# ref_price = prix "marché" approximatif, sert à calculer le % de bonne affaire.
SEARCHES = [
    {
        "name": "Fear of God Essentials",
        "queries": [
            "essentials fear of god",
            "fear of god essentials hoodie",
            "essentials sweat",
            "essentials t-shirt",
            "essentials jogging",
        ],
        "must_all": [],
        "must_any": ["essentials"],
        "ref_price": 60,
    },
    {
        "name": "Nike Tech Fleece",
        "queries": [
            "nike tech fleece",
            "nike tech fleece veste",
            "nike tech fleece pantalon",
            "nike tech",
        ],
        "must_all": ["nike", "tech"],
        "must_any": [],
        "ref_price": 70,
    },
    {
        "name": "Nike Running Elite",
        "queries": [
            "nike phenom elite",
            "nike phenom",
            "nike aeroswift",
            "nike dri-fit adv running",
            "nike running elite",
        ],
        "must_all": ["nike"],
        "must_any": ["phenom", "aeroswift", "elite", "adv"],
        "ref_price": 50,
    },
]

# Mots qui excluent une annonce (contrefaçons, enfants)
FAKE_RE = r"replica|réplica|fake|dupe|inspir|contrefa|copie|1:1"
KIDS_RE = r"\b(enfants?|kids?|junior|juniors|gar[cç]ons?|filles?|b[eé]b[eé]s?|baby|ados?|\d{1,2}\s?(ans|years))\b"
