
"""V13.3 multilingual intelligence enrichment.

Extends existing rules without changing collector configuration.
Country mentions are kept separate from migration-route evidence.
"""

import re
import unicodedata
from collections import defaultdict
from copy import deepcopy


REGION_ADDITIONS = {
    "WESTERN_MEDITERRANEAN": [
        "tangier", "tanger", "tetouan", "tétouan",
        "castillejos", "beni ensar", "belyounech",
        "gibraltar strait", "estrecho de gibraltar",
        "Сеуте", "Сеуты", "Мелилье",
        "Гибралтарский пролив", "Танжер",
        "طنجة", "تطوان", "الفنيدق", "الناظور",
        "باب سبتة", "معبر سبتة"
    ],
    "CENTRAL_MEDITERRANEAN": [
        "sicily", "sicilia", "sicile", "szicília",
        "strait of sicily", "porto empedocle",
        "poz zallo".replace(" ", ""),
        "lampione", "kerkennah", "zuwarah",
        "Лампедузе", "Лампедузы", "Сицилия",
        "Сицилии", "сицилийский пролив",
        "جزيرة لامبيدوزا", "صقلية", "قرقنة"
    ],
    "EASTERN_MEDITERRANEAN": [
        "crete", "crète", "creta", "kréta",
        "gavdos", "farmakonisi", "agathonisi",
        "greek turkish border", "turkish greek border",
        "maritsa river", "evros river",
        "Крит", "Крите", "Лесбосе", "Эврос",
        "Κρήτη", "Γαύδος", "Έβρος",
        "كريت", "جزيرة كريت", "نهر إيفروس"
    ],
    "WESTERN_AFRICAN_ROUTE": [
        "canarias", "la gomera", "la palma island",
        "cayucos", "ruta canaria", "route des canaries",
        "canary islands route",
        "Канарских островах", "Канарских островов",
        "Канарские острова", "канарский маршрут",
        "طريق جزر الكناري", "جزر الكناري الإسبانية"
    ],
    "WESTERN_BALKANS": [
        "balkan migration corridor",
        "western balkans migration route",
        "serbian hungarian border",
        "hungarian serbian border",
        "croatian bosnian border",
        "bosnia croatia border",
        "serbia north macedonia border",
        "kiskunhalas", "kelebija", "келебия",
        "суботица", "суботице", "хоргош",
        "сербско венгерская граница",
        "балканского маршрута",
        "балканском маршруте",
        "srpsko mađarska granica",
        "mađarsko srpska granica",
        "бихаћ", "граница србије и мађарске",
        "kufiri serbi hungari",
        "الحدود بين صربيا والمجر"
    ],
    "EASTERN_LAND_BORDER": [
        "polish belarus border",
        "poland belarusian border",
        "lithuanian belarusian border",
        "latvian belarusian border",
        "finland russia border",
        "finnish russian border",
        "białowieża", "bialowieza",
        "польско белорусской границе",
        "границе польши и беларуси",
        "граница польши и белоруссии",
        "границе польши и белоруссии",
        "белорусско польская граница",
        "граница россии и финляндии",
        "granica z białorusią",
        "granicy polsko białoruskiej",
        "الحدود بين بولندا وبيلاروسيا"
    ],
    "ENGLISH_CHANNEL": [
        "small boat crossings",
        "crossing the english channel",
        "channel migrant crossings",
        "pas de calais",
        "traversée de la manche",
        "cruce del canal de la mancha",
        "пересечение ла манша",
        "через ла манш", "عبور بحر المانش"
    ],
    "NORTH_AFRICA": [
        "maghreb", "magreb", "magrib",
        "магриб", "марокко", "алжире",
        "ливии", "тунисе", "египте",
        "المغرب العربي", "شمال إفريقيا"
    ],
    "SAHEL": [
        "mali", "niger", "burkina faso",
        "chad", "tchad",
        "сахеля", "сахеле", "мали",
        "буркина фасо", "чад",
        "مالي", "النيجر", "بوركينا فاسو", "تشاد"
    ],
    "HORN_OF_AFRICA": [
        "eritrea", "ethiopian border",
        "somali coast", "sudan", "south sudan",
        "эфиопия", "эфиопии", "эритрея",
        "эритрее", "джибути", "судан",
        "السودان", "جنوب السودان"
    ],
    "MIDDLE_EAST": [
        "iran", "israel", "yemen",
        "saudi arabia", "united arab emirates",
        "иран", "иране", "ирана",
        "сирии", "ираке", "ливане",
        "израиль", "йемен",
        "ближнем востоке",
        "إيران", "إسرائيل", "اليمن",
        "السعودية", "الإمارات"
    ],
    "BLACK_SEA": [
        "черном море", "чёрном море",
        "черного моря", "чёрного моря",
        "чорне море", "чорному морі",
        "marea neagră", "morze czarne"
    ],
    "NORTH_AMERICA": [
        "us mexico border",
        "texas mexico border",
        "frontera méxico estados unidos",
        "граница сша и мексики",
        "американо мексиканская граница",
        "границе сша и мексики",
        "الحدود بين المكسيك والولايات المتحدة"
    ],
    "CENTRAL_SOUTH_AMERICA": [
        "darien jungle", "darien crossing",
        "panama colombia border",
        "frontera colombia panamá",
        "дарьенский пробел", "дарьенский перешеек",
        "دارين", "الحدود بين بنما وكولومبيا"
    ],
    "SOUTH_ASIA": [
        "afghanistan", "pakistan", "india",
        "afghan pakistan border",
        "torkham", "chaman border",
        "афганистан", "афганистане",
        "пакистан", "пакистане",
        "индия", "индии",
        "افغانستان", "پاکستان", "ہندوستان",
        "أفغانستان", "باكستان", "الهند"
    ],
    "ASIA_PACIFIC": [
        "myanmar", "bangladesh", "thailand",
        "malaysia", "indonesia",
        "мьянма", "мьянме", "бангладеш",
        "таиланд", "малайзия",
        "ميانمار", "بنغلاديش", "ماليزيا"
    ]
}


TOPIC_ADDITIONS = {
    "migration_routes": [
        "migration routes", "migrant crossings",
        "irregular migration", "irregular migrants",
        "migrant journey", "migrants crossed",
        "migrants crossing", "migrants arrived",
        "migrant arrivals", "migrant boat",
        "migrant boats", "refugee arrivals",
        "rutas migratorias", "llegada de migrantes",
        "cruce de migrantes", "migration irrégulière",
        "arrivée de migrants", "routes migratoires",
        "illegale migration", "irreguläre migration",
        "göçmen rotası", "düzensiz göç",
        "illegális migráció", "migránsok érkeztek",
        "миграционные маршруты",
        "миграционных маршрутов",
        "нелегальная миграция",
        "незаконная миграция",
        "нелегальной миграции",
        "незаконной миграции",
        "нерегулярная миграция",
        "пересечение границы",
        "пересечения границы",
        "прибытие мигрантов",
        "маршруты мигрантов",
        "нелегальні мігранти",
        "الهجرة غير الشرعية",
        "الهجرة غير النظامية",
        "المهاجرين غير النظاميين",
        "وصول المهاجرين", "قوارب المهاجرين",
        "عبور المهاجرين",
        "مهاجرت غیرقانونی",
        "غیر قانونی ہجرت"
    ],
    "border_security": [
        "border guards", "border checks",
        "border enforcement", "border protection",
        "border controls", "border patrols",
        "border apprehensions", "border crossings prevented",
        "migration enforcement",
        "contrôles aux frontières",
        "gardes frontières",
        "controles fronterizos", "policía fronteriza",
        "grenzkontrolle", "grenzkontrollen",
        "sınır kontrolü", "sınır muhafızları",
        "határellenőrzés", "határőrök",
        "határrendészet", "határzár",
        "пограничники", "пограничного контроля",
        "пограничные службы",
        "пограничная служба",
        "охраны границы",
        "задержание мигрантов",
        "задержали мигрантов",
        "незаконное пересечение границы",
        "прикордонники", "прикордонний контроль",
        "straż graniczna", "kontrola graniczna",
        "مراقبة الحدود", "حرس السواحل",
        "خفر السواحل", "ضبط المهاجرين",
        "توقيف المهاجرين", "اعتراض المهاجرين"
    ],
    "human_smuggling": [
        "migrant smugglers", "human smugglers",
        "people smugglers", "smuggling networks",
        "migrant smuggler", "people smuggler",
        "smugglers of migrants",
        "réseau de passeurs", "réseaux de passeurs",
        "traficantes de migrantes",
        "traficante de migrantes",
        "red de tráfico de migrantes",
        "schleusernetzwerk", "schleuserbanden",
        "göçmen kaçakçıları",
        "embercsempészek", "embercsempészeket",
        "embercsempész-hálózat",
        "незаконная перевозка мигрантов",
        "незаконная переправка мигрантов",
        "организация незаконной миграции",
        "организации незаконной миграции",
        "контрабанда мигрантов",
        "перевозчики нелегальных мигрантов",
        "تهريب المهاجرين", "تهريب مهاجرين",
        "مهربي المهاجرين", "مهربو البشر",
        "شبكة لتهريب المهاجرين",
        "قاچاق مهاجران"
    ],
    "migration_policy": [
        "asylum seekers", "asylum applications",
        "asylum system", "asylum law",
        "immigration law", "immigration reform",
        "migration legislation",
        "deportations", "deported migrants",
        "return of migrants", "migrant returns",
        "residence permits", "migration agreement",
        "demandeurs d asile", "droit d asile",
        "solicitantes de asilo", "ley de extranjería",
        "asylbewerber", "abschiebungen",
        "göç yasası", "sığınma başvurusu",
        "menedékkérők", "menedékkérelem",
        "menekültügyi szabályozás",
        "миграционной политики",
        "миграционное законодательство",
        "миграционного законодательства",
        "миграционные законы",
        "миграционный закон",
        "депортация мигрантов",
        "депортации мигрантов",
        "выдворение мигрантов",
        "вид на жительство",
        "миграционный учет",
        "миграционного учета",
        "миграционный учёт",
        "миграционного учёта",
        "получение убежища",
        "طلب اللجوء", "طلبات اللجوء",
        "طالبي اللجوء", "ترحيل المهاجرين",
        "تصاريح الإقامة", "قوانين الهجرة"
    ],
    "humanitarian_situation": [
        "migrants rescued", "rescued migrants",
        "refugees rescued", "migrants drowned",
        "migrant boat sank", "migrants missing",
        "refugee camps", "humanitarian assistance",
        "migrant shipwrecks",
        "migrants secourus", "migrants disparus",
        "migrantes rescatados", "migrantes desaparecidos",
        "menekültek mentése", "migránsok mentése",
        "menekülttáborok",
        "спасение мигрантов",
        "спасли мигрантов",
        "спасены мигранты",
        "гибель мигрантов",
        "погибли мигранты",
        "лагерь беженцев",
        "лагеря беженцев",
        "гуманитарная помощь",
        "гуманитарного кризиса",
        "إنقاذ مهاجرين", "إنقاذ المهاجرين",
        "انتشال جثث المهاجرين",
        "مهاجرون مفقودون", "مخيمات اللاجئين",
        "غرق مهاجرين"
    ],
    "security_related": [
        "hybrid threats", "hybrid warfare",
        "hybrid attack", "hybrid attacks",
        "hybrid operation",
        "weaponised migration", "weaponized migration",
        "instrumentalised migration",
        "instrumentalized migration",
        "state sponsored migration",
        "migration as a weapon",
        "migration as a political tool",
        "migration as a hybrid threat",
        "hibrid művelet", "hibrid fenyegetések",
        "migráció instrumentalizálása",
        "menaces hybrides", "guerre hybride",
        "amenazas híbridas", "guerra híbrida",
        "hybride kriegsführung",
        "гибридные угрозы",
        "гибридной угрозы",
        "гибридная война",
        "гибридной войны",
        "гибридная атака",
        "гибридные атаки",
        "миграция как оружие",
        "миграции как оружия",
        "инструментализация миграции",
        "инструментализации миграции",
        "гибридна загроза",
        "zagrożenia hybrydowe",
        "تهديدات هجينة", "حرب هجينة",
        "استخدام الهجرة كسلاح",
        "استخدام المهاجرين كسلاح"
    ],
    "pro_migration_messaging": [
        "refugees are welcome",
        "migrants are welcome",
        "protect refugee rights",
        "welcome all refugees",
        "беженцам добро пожаловать",
        "защита прав мигрантов",
        "حماية حقوق المهاجرين",
        "حقوق اللاجئين"
    ],
    "anti_migration_messaging": [
        "stop illegal immigration",
        "stop illegal migration",
        "end mass immigration",
        "close borders to migrants",
        "против миграции",
        "против массовой миграции",
        "остановить миграцию",
        "остановить массовую миграцию",
        "прекратить массовую миграцию",
        "وقف الهجرة غير الشرعية",
        "وقف تدفق المهاجرين"
    ],
    "verification_related": [
        "fact checking", "fact checks",
        "false claims", "misleading claims",
        "information manipulation",
        "coordinated disinformation",
        "disinformation campaign",
        "fake information",
        "dezinformációs kampány",
        "hamis információ",
        "дезинформации",
        "дезинформационная кампания",
        "ложная информация",
        "ложные сведения",
        "проверка фактов",
        "манипуляция информацией",
        "інформаційні маніпуляції",
        "حملة تضليل", "التضليل الإعلامي",
        "معلومات كاذبة", "التحقق من المعلومات"
    ],
    "human_trafficking": [
        "trafficking victims",
        "victims of human trafficking",
        "human trafficking network",
        "human trafficking networks",
        "labour exploitation",
        "labor exploitation",
        "sexual exploitation",
        "exploitation of migrants",
        "торговля людьми",
        "торговли людьми",
        "жертвы торговли людьми",
        "принудительный труд",
        "трудовая эксплуатация",
        "торгівля людьми",
        "ضحايا الاتجار بالبشر",
        "الإتجار بالبشر",
        "استغلال العمال",
        "العمل القسري"
    ]
}


# Country names are geographic mentions, not route evidence.
COUNTRY_ALIASES = {
    "RU": [
        "Russia", "Russian Federation", "Россия",
        "России", "Россию", "Россией",
        "Российская Федерация", "Moscow", "Москва",
        "Москве", "Москвы", "Котельники",
        "Россияда", "Москвада", "روسيا"
    ],
    "BY": [
        "Belarus", "Belorussia", "Беларусь",
        "Беларуси", "Белоруссия", "Белоруссии",
        "беларусь", "Białoruś", "Białorusi",
        "беларусь", "بيلاروسيا"
    ],
    "UA": [
        "Ukraine", "Украина", "Украине",
        "Украины", "Україна", "Україні",
        "України", "Ukraina", "أوكرانيا"
    ],
    "PL": [
        "Poland", "Polska", "Polsce", "Polski",
        "Польша", "Польше", "Польши", "بولندا"
    ],
    "RS": [
        "Serbia", "Srbija", "Srbiji", "Srbije",
        "Сербия", "Сербии", "Србија",
        "Србији", "صربيا", "Szerbia"
    ],
    "HU": [
        "Hungary", "Magyarország", "Magyarországon",
        "Hongrie", "Hungría", "Mađarska",
        "Венгрия", "Венгрии", "المجر"
    ],
    "BA": [
        "Bosnia", "Bosnia and Herzegovina",
        "Bosna i Hercegovina", "Босния",
        "Боснии", "Босна и Херцеговина",
        "البوسنة والهرسك"
    ],
    "HR": [
        "Croatia", "Hrvatska", "Hrvatskoj",
        "Хорватия", "Хорватии",
        "Horvátország", "كرواتيا"
    ],
    "AL": [
        "Albania", "Shqipëria", "Shqipëri",
        "Албания", "Албании", "ألبانيا"
    ],
    "MK": [
        "North Macedonia", "Северная Македония",
        "Северной Македонии", "Северна Македонија",
        "Észak-Macedónia", "مقدونيا الشمالية"
    ],
    "MA": [
        "Morocco", "Maroc", "Marruecos",
        "Marokkó", "Марокко", "المغرب", "Fas"
    ],
    "ES": [
        "Spain", "España", "Espagne",
        "Spanyolország", "Испания",
        "Испании", "إسبانيا"
    ],
    "IT": [
        "Italy", "Italia", "Italie",
        "Olaszország", "Италия",
        "Италии", "إيطاليا"
    ],
    "GR": [
        "Greece", "Grecia", "Grèce",
        "Ελλάδα", "Ελλάδας", "Греция",
        "Греции", "Görögország", "اليونان"
    ],
    "TR": [
        "Turkey", "Türkiye", "Turquie",
        "Турция", "Турции", "تركيا",
        "Törökország"
    ],
    "LY": [
        "Libya", "Libye", "Libia",
        "Ливия", "Ливии", "ليبيا", "Líbia"
    ],
    "TN": [
        "Tunisia", "Tunisie", "Túnez",
        "Тунис", "Тунисе", "تونس", "Tunézia"
    ],
    "DZ": [
        "Algeria", "Algérie", "Argelia",
        "Алжир", "Алжире", "الجزائر", "Algéria"
    ],
    "FR": [
        "France", "Francia", "Frankreich",
        "Franciaország", "Франция",
        "Франции", "فرنسا"
    ],
    "DE": [
        "Germany", "Deutschland", "Allemagne",
        "Alemania", "Németország",
        "Германия", "Германии", "ألمانيا"
    ],
    "GB": [
        "United Kingdom", "Great Britain",
        "Великобритания", "Великобритании",
        "Nagy-Britannia", "المملكة المتحدة"
    ],
    "AF": [
        "Afghanistan", "Афганистан",
        "Афганистане", "Афганистана",
        "افغانستان", "أفغانستان"
    ],
    "PK": [
        "Pakistan", "Пакистан", "Пакистане",
        "Пакистана", "پاکستان", "باكستان"
    ],
    "SY": [
        "Syria", "Syrie", "Siria",
        "Сирия", "Сирии", "سوريا", "Szíria"
    ],
    "IQ": [
        "Iraq", "Irak", "Ирак",
        "Ираке", "Ирака", "العراق"
    ],
    "IR": [
        "Iran", "Иран", "Иране",
        "Ирана", "ایران", "إيران"
    ],
    "UZ": [
        "Uzbekistan", "O‘zbekiston",
        "Узбекистан", "Узбекистане",
        "Узбекистана", "Ўзбекистон",
        "أوزبكستان"
    ],
    "TJ": [
        "Tajikistan", "Таджикистан",
        "Таджикистане", "Таджикистана",
        "Тоҷикистон", "طاجيكستان"
    ],
    "KG": [
        "Kyrgyzstan", "Кыргызстан",
        "Кыргызстане", "Киргизия",
        "Киргизии", "قيرغيزستان"
    ],
    "KZ": [
        "Kazakhstan", "Казахстан",
        "Казахстане", "Казахстана",
        "Қазақстан", "كازاخستان"
    ],
    "MR": [
        "Mauritania", "Mauritanie",
        "Мавритания", "Мавритании",
        "موريتانيا", "Mauritánia"
    ],
    "SN": [
        "Senegal", "Sénégal", "Сенегал",
        "Сенегале", "السنغال", "Szenegál"
    ],
    "EG": [
        "Egypt", "Égypte", "Egipto",
        "Египет", "Египте", "مصر", "Egyiptom"
    ],
    "US": [
        "United States", "USA",
        "Estados Unidos", "États-Unis",
        "США", "Соединенные Штаты",
        "الولايات المتحدة"
    ],
    "MX": [
        "Mexico", "México", "Mexique",
        "Мексика", "Мексике", "المكسيك"
    ]
}


def normalize_enriched(value):
    """Unicode normalization preserving non-Latin scripts."""
    text = unicodedata.normalize(
        "NFKC", str(value or "")
    ).casefold()

    text = text.replace("ё", "е")
    text = text.replace("ـ", "")

    # Arabic vowel marks.
    text = re.sub(
        r"[\u064b-\u065f\u0670]",
        "",
        text
    )

    # Common Arabic/Persian character variants.
    text = text.translate(str.maketrans({
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ي": "ی",
        "ك": "ک"
    }))

    text = re.sub(
        r"https?://\S+|www\.\S+",
        " ",
        text,
        flags=re.I
    )

    # Preserve combining marks in Indic and other scripts.
    text = "".join(
        char if (
            char.isalnum()
            or unicodedata.category(char).startswith("M")
        ) else " "
        for char in text
    )

    return " ".join(text.split())


def compile_keywords(keywords):
    normalized = {
        normalize_enriched(word)
        for word in keywords
    } - {""}

    ordered = sorted(
        normalized,
        key=lambda word: (-len(word), word)
    )

    if not ordered:
        return re.compile(r"(?!)")

    return re.compile(
        r"(?<!\w)(?:"
        + "|".join(re.escape(word) for word in ordered)
        + r")(?!\w)"
    )


def enrich_rules(base_rules):
    """Return extended rules without changing the input."""
    rules = deepcopy(base_rules)

    for category, additions in REGION_ADDITIONS.items():
        if category in rules["regions"]:
            original = rules["regions"][category]["keywords"]
            rules["regions"][category]["keywords"] = sorted(
                set(original + additions)
            )

    for category, additions in TOPIC_ADDITIONS.items():
        if category in rules["topics"]:
            original = rules["topics"][category]["keywords"]
            rules["topics"][category]["keywords"] = sorted(
                set(original + additions)
            )

    rules["rules_version"] = "13.3"

    return rules


class IntelligenceEnrichment:

    def __init__(self, base_rules):
        self.rules = enrich_rules(base_rules)

        self.region_patterns = {
            key: compile_keywords(value["keywords"])
            for key, value in self.rules["regions"].items()
        }

        self.topic_patterns = {
            key: compile_keywords(value["keywords"])
            for key, value in self.rules["topics"].items()
        }

        self.country_patterns = {
            key: compile_keywords(value)
            for key, value in COUNTRY_ALIASES.items()
        }

        self.global_pattern = compile_keywords(
            self.rules.get("global_context_keywords", [])
        )

    def classify(self, raw_text):
        text = normalize_enriched(raw_text)

        regions = sorted(
            key
            for key, pattern in self.region_patterns.items()
            if pattern.search(text)
        )

        topics = sorted(
            key
            for key, pattern in self.topic_patterns.items()
            if pattern.search(text)
        )

        countries = sorted(
            key
            for key, pattern in self.country_patterns.items()
            if pattern.search(text)
        )

        return {
            "regions": regions,
            "topics": topics,
            "countries": countries,
            "global_context": bool(
                self.global_pattern.search(text)
            )
        }

    def statistics(self):
        return {
            "rules_version": self.rules["rules_version"],
            "region_categories": len(self.region_patterns),
            "topic_categories": len(self.topic_patterns),
            "country_categories": len(self.country_patterns),
            "region_keywords": sum(
                len(item["keywords"])
                for item in self.rules["regions"].values()
            ),
            "topic_keywords": sum(
                len(item["keywords"])
                for item in self.rules["topics"].values()
            )
        }
