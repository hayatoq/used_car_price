import re
from bisect import bisect_left
from collections import defaultdict

PAGE_SIZE = 24
MAX_QUERY_EDITS = 2
RANGE_FIELDS = ('price', 'model_year', 'milage')
FILTER_FIELDS = ('fuel', 'gearbox', 'color', 'accident')
BRAND_NAMES = {
    'Land': 'Land Rover',
    'Aston': 'Aston Martin',
    'Alfa': 'Alfa Romeo',
}
FUEL_NAMES = {
    'Gasoline': 'Бензин',
    'Diesel': 'Дизель',
    'Hybrid': 'Гибрид',
    'Plug-In Hybrid': 'Подключаемый гибрид',
    'E85 Flex Fuel': 'Бензин / E85',
    'Electric': 'Электро',
}
COLORS = (
    (r'black|ebony|obsidian', 'Чёрный'),
    (r'white|bianco|wind chill', 'Белый'),
    (r'silver', 'Серебристый'),
    (r'gr[ae]y|slate|satin steel', 'Серый'),
    (r'blue|\bblu\b|blueprint', 'Синий'),
    (r'red|rosso|scarlet|maroon|sangria|ember', 'Красный'),
    (r'green|dark moss', 'Зелёный'),
    (r'beige|\btan\b', 'Бежевый'),
    (r'orange|mango', 'Оранжевый'),
    (r'brown', 'Коричневый'),
    (r'gold', 'Золотистый'),
    (r'yellow|hellayella', 'Жёлтый'),
    (r'purple|plum', 'Фиолетовый'),
)
GEARBOXES = (
    (r'cvt', 'Вариатор'),
    (r'auto-shift', 'Робот'),
    (r'\bM/T\b|manual', 'Механика'),
    (r'dual shift', 'Автомат с ручным режимом'),
    (r'\bA/T\b|automatic', 'Автомат'),
)
ACCIDENTS = {
    'None reported': 'Нет записей',
    'At least 1 accident or damage reported': 'Есть запись',
}
MISSING = 'Не указано'


def normalize(text):
    text = ''.join(c if c.isalpha() or c in '0123456789' else ' ' for c in text.lower())
    cleaned = ' '.join(text.split())
    return re.sub(r'\b(\d{1,3}) ([a-z])\b', r'\1\2', cleaned, flags=re.ASCII)


def edit_distance(first, second):
    # Перестановка соседних букв считается одной правкой.
    costs = [list(range(len(second) + 1))]
    for i, a in enumerate(first, 1):
        row = [i]
        previous = costs[i - 1]
        for j, b in enumerate(second, 1):
            cost = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (a != b))
            if i > 1 and j > 1 and a == second[j - 2] and b == first[i - 2]:
                cost = min(cost, costs[i - 2][j - 2] + 1)
            row.append(cost)
        costs.append(row)
    return costs[-1][-1]


def category_name(value, rules, default):
    for pattern, name in rules:
        if re.search(pattern, value, re.I | re.ASCII):
            return name

    return default


def filter_values(details):
    missing = ('', '–', MISSING, 'not supported')
    fuel = details['fuel_type']
    if fuel in missing:
        engine = details['engine'].lower()

        if 'electric' in engine and 'gas' not in engine:
            fuel = 'Electric'
        else:
            fuel = MISSING

    color = MISSING
    body_color = details['ext_col']
    if body_color not in missing:
        color = category_name(body_color, COLORS, 'Другой цвет')

    return {
        'fuel': FUEL_NAMES.get(fuel, fuel),
        'gearbox': category_name(details['transmission'], GEARBOXES, MISSING),
        'color': color,
        'accident': ACCIDENTS.get(details['accident'], MISSING),
    }


class Catalog:
    def __init__(self, cards, attributes):
        self.cards = {card['id']: card for card in cards}
        self.words = {}
        self.word_ids = defaultdict(set)
        self.year_ids = defaultdict(set)
        self.brand_spelling = {}
        self.brand_ids = defaultdict(set)
        self.filter_ids = {field: defaultdict(set) for field in FILTER_FIELDS}

        for card in cards:
            identifier = card['id']
            brand = card['brand']
            title = f'{brand} {card["model"]}'
            words = normalize(title).split()
            self.words[identifier] = words

            for word in words:
                self.word_ids[word].add(identifier)

            # F-150 можно найти и по «f150», и по «150».
            for prefix, digits in re.findall(r'\b([a-z]+)-([0-9]+)\b', title.lower()):
                self.word_ids[prefix + digits].add(identifier)

            year = str(card['model_year'])
            self.year_ids[year].add(identifier)
            self.brand_spelling[normalize(brand)] = brand
            display_brand = BRAND_NAMES.get(brand, brand)
            self.brand_ids[display_brand].add(identifier)

            car_filters = filter_values(attributes[identifier])
            for field, value in car_filters.items():
                self.filter_ids[field][value].add(identifier)

        self.vocabulary = sorted(self.word_ids)
        self.fuzzy_words = [word for word in self.vocabulary if len(word) >= 3 and word.isalpha()]

        self.order = {'': list(self.cards)}
        for field in RANGE_FIELDS:
            values = {key: card[field] for key, card in self.cards.items()}
            self.order[f'{field}:asc'] = sorted(values, key=values.get)
            self.order[f'{field}:desc'] = sorted(values, key=values.get, reverse=True)

        self.options = {field: list(index) for field, index in self.filter_ids.items()}

    def matching_brands(self, query):
        query = query.lower()
        if not query:
            return []

        matches = [name for name in self.brand_ids if query in name.lower()]
        return sorted(matches, key=str.lower)

    def exact_ids(self, term):
        if re.fullmatch(r'[0-9]{4}', term):
            # Четыре цифры могут быть годом выпуска или частью модели (RAM 1500).
            return self.year_ids.get(term, set()) | self.word_ids.get(term, set())
        if re.search(r'[a-z][0-9]|[0-9][a-z]', term):
            return self.word_ids.get(term, set())

        start = bisect_left(self.vocabulary, term)
        matches = set()
        for i in range(start, len(self.vocabulary)):
            word = self.vocabulary[i]
            if not word.startswith(term):
                break
            matches.update(self.word_ids[word])

        if re.fullmatch(r'[0-9]{1,3}', term):
            for year, identifiers in self.year_ids.items():
                if year.startswith(term):
                    matches.update(identifiers)
        return matches

    def spelling_distances(self, term):
        if len(term) < 3 or not term.isalpha():
            return {}

        limit = 1 if len(term) < 5 else 2
        distances = {}
        for word in self.fuzzy_words:
            if abs(len(word) - len(term)) > limit:
                continue

            distance = edit_distance(term, word)
            if distance <= limit:
                distances[word] = distance

        return distances

    # Исправляем опечатки только при отсутствии точных совпадений.
    def search(self, query):
        terms = normalize(query).split()
        if not terms:
            if query.strip():
                return set(), ''
            return self.cards.keys(), ''

        exact_by_term = [self.exact_ids(term) for term in terms]
        exact_matches = set.intersection(*exact_by_term)
        if exact_matches:
            return exact_matches, ''

        candidates = set(self.cards)
        variants = []
        for term, exact in zip(terms, exact_by_term):
            distances = self.spelling_distances(term)
            matches = exact.copy()
            for word in distances:
                matches.update(self.word_ids[word])
            candidates.intersection_update(matches)
            if not candidates:
                return set(), ''
            variants.append((term, exact, distances))

        results = defaultdict(dict)
        for car_id in candidates:
            score = 0
            corrected = []
            for term, exact, distances in variants:
                word = term
                if car_id not in exact:
                    words = [w for w in self.words[car_id] if w in distances]
                    word = min(words, key=distances.get)
                    score += distances[word]
                corrected.append(self.brand_spelling.get(word, word))
            if score <= MAX_QUERY_EDITS:
                results[score][car_id] = ' '.join(corrected)

        if not results:
            return set(), ''
        best = results[min(results)]
        corrections = set(best.values())
        return set(best), corrections.pop() if len(corrections) == 1 else ''

    def page(self, query, sort, offset, brand, categories, ranges):
        matches, correction = self.search(query)
        if brand:
            brand_matches = set()
            for name in self.matching_brands(brand):
                brand_matches.update(self.brand_ids[name])
            matches = matches & brand_matches

        for field, value in categories.items():
            matches = matches & self.filter_ids[field].get(value, set())

        for field, lower_bound, upper_bound in ranges:
            matches = {
                identifier for identifier in matches
                if lower_bound <= self.cards[identifier][field] <= upper_bound
            }

        ordered = self.order.get(sort, self.order[''])
        ids = [car_id for car_id in ordered if car_id in matches]
        end = offset + PAGE_SIZE
        return {
            'items': [self.cards[car_id] for car_id in ids[offset:end]],
            'total': len(self.cards),
            'matched': len(ids),
            'correction': correction,
            'next_offset': end if end < len(ids) else None,
        }
