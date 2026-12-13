import re
from bisect import bisect_left
from collections import defaultdict
from itertools import islice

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


# Приводит запись марки и модели к общему виду: «BMW 330 i» становится «bmw 330i».
def normalize(text):
    characters = []
    for char in text.lower():
        if char.isalpha() or char in '0123456789':
            characters.append(char)
        else:
            characters.append(' ')

    words = ''.join(characters).split()
    cleaned = ' '.join(words)
    return re.sub(r'\b(\d{1,3}) ([a-z])\b', r'\1\2', cleaned, flags=re.ASCII)


# Считает вставки, удаления, замены и перестановки соседних букв.
def edit_distance(first, second):
    # Каждая клетка хранит число правок для двух начальных частей слов.
    costs = [list(range(len(second) + 1))]
    for row in range(1, len(first) + 1):
        costs.append([row] + [0] * len(second))

    for row, first_char in enumerate(first, 1):
        for column, second_char in enumerate(second, 1):
            delete_cost = costs[row - 1][column] + 1
            insert_cost = costs[row][column - 1] + 1
            replacement = 0 if first_char == second_char else 1
            replace_cost = costs[row - 1][column - 1] + replacement
            best_cost = min(delete_cost, insert_cost, replace_cost)

            if row > 1 and column > 1:
                previous_first = first[row - 2]
                previous_second = second[column - 2]
                if first_char == previous_second and second_char == previous_first:
                    swap_cost = costs[row - 2][column - 2] + 1
                    best_cost = min(best_cost, swap_cost)

            costs[row][column] = best_cost

    return costs[len(first)][len(second)]


# Находит название категории по первому подходящему правилу.
def category_name(value, rules, default):
    for pattern, name in rules:
        if re.search(pattern, value, re.I | re.ASCII):
            return name

    return default


# Объединяет сходные значения CSV для фильтра. В карточке сохраняются исходные поля.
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
    # Один раз строит индекс слов, значения фильтров и порядок для каждой сортировки.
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

            # Для «F-150» сохраняем и слитный код «f150», не теряя поиск по «150».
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
        self.fuzzy_words = []
        for word in self.vocabulary:
            if len(word) >= 3 and word.isalpha():
                self.fuzzy_words.append(word)

        # Каждый порядок сортировки готовится при запуске и переиспользуется в запросах.
        self.order = {'': list(self.cards)}
        for field in RANGE_FIELDS:
            for direction in ('asc', 'desc'):
                sort_key = f'{field}:{direction}'
                descending = direction == 'desc'
                self.order[sort_key] = sorted(
                    self.cards,
                    key=lambda identifier: self.cards[identifier][field],
                    reverse=descending,
                )

        self.options = {field: list(index) for field, index in self.filter_ids.items()}

    # Ищет введённый текст в названиях марок из каталога.
    def matching_brands(self, query):
        query = query.lower()
        if not query:
            return []

        matches = [name for name in self.brand_ids if query in name.lower()]
        return sorted(matches, key=str.lower)

    # Ищет год целиком, код модели целиком, обычные слова по началу.
    def exact_ids(self, term):
        if re.fullmatch(r'[0-9]{4}', term):
            # Четыре цифры могут быть годом выпуска или частью модели (RAM 1500).
            return self.year_ids.get(term, set()) | self.word_ids.get(term, set())
        if re.search(r'[a-z][0-9]|[0-9][a-z]', term):
            return self.word_ids.get(term, set())

        # В отсортированном словаре слова с одинаковым началом идут подряд.
        start = bisect_left(self.vocabulary, term)
        end = bisect_left(self.vocabulary, term + '\U0010ffff')
        matches = set()
        for word in self.vocabulary[start:end]:
            matches.update(self.word_ids[word])

        if re.fullmatch(r'[0-9]{1,3}', term):
            for year, identifiers in self.year_ids.items():
                if year.startswith(term):
                    matches.update(identifiers)
        return matches

    # При опечатке сравнивает слово один раз с каждым подходящим словом словаря.
    def spelling_distances(self, term):
        if len(term) < 3 or not term.isalpha():
            return {}

        limit = 1 if len(term) < 5 else 2
        distances = {}
        for word in self.fuzzy_words:
            length_difference = abs(len(word) - len(term))
            if length_difference > limit:
                continue

            distance = edit_distance(term, word)
            if distance <= limit:
                distances[word] = distance

        return distances

    # Сначала ищет прямые совпадения. При опечатке выбирает объявления с минимумом правок.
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

        # В кандидаты попадают объявления, где есть совпадение для каждого слова запроса.
        distances_by_term = []
        candidates_by_term = []
        for term, exact_ids in zip(terms, exact_by_term):
            distances = self.spelling_distances(term)
            distances_by_term.append(distances)

            candidate_ids = exact_ids.copy()
            for word in distances:
                candidate_ids.update(self.word_ids[word])
            candidates_by_term.append(candidate_ids)

        candidates = set.intersection(*candidates_by_term)
        best_score = MAX_QUERY_EDITS
        found = set()
        corrections = set()

        for identifier in candidates:
            score = 0
            corrected = []
            for term, exact_ids, distances in zip(terms, exact_by_term, distances_by_term):
                word = term
                if identifier not in exact_ids:
                    spellings = [value for value in self.words[identifier] if value in distances]
                    word = min(spellings, key=distances.get)
                    score += distances[word]
                corrected.append(self.brand_spelling.get(word, word))

            if score > best_score:
                continue
            if score < best_score:
                best_score = score
                found.clear()
                corrections.clear()

            found.add(identifier)
            corrections.add(' '.join(corrected))

        correction = ''
        if len(corrections) == 1:
            correction = next(iter(corrections))

        return found, correction

    # Собирает пересечение фильтров, считает совпадения и отдаёт до 24 карточек.
    def page(self, query, sort, offset, brand, categories, ranges):
        matches, correction = self.search(query)
        if brand:
            brand_matches = set()
            for name in self.matching_brands(brand):
                brand_matches.update(self.brand_ids[name])
            matches = matches & brand_matches

        for field, value in categories.items():
            category_matches = self.filter_ids[field].get(value, set())
            matches = matches & category_matches

        for field, lower_bound, upper_bound in ranges:
            matches = {
                identifier for identifier in matches
                if lower_bound <= self.cards[identifier][field] <= upper_bound
            }

        ordered = self.order.get(sort, self.order[''])
        matched_count = len(matches)
        end = offset + PAGE_SIZE
        if matched_count == len(self.cards):
            page_ids = ordered[offset:end]
        elif offset >= matched_count:
            page_ids = []
        else:
            ordered_matches = (identifier for identifier in ordered if identifier in matches)
            page_ids = islice(ordered_matches, offset, end)

        items = [self.cards[identifier] for identifier in page_ids]
        position_after_page = offset + len(items)
        next_offset = None
        if position_after_page < matched_count:
            next_offset = position_after_page

        return {
            'items': items,
            'total': len(self.cards),
            'matched': matched_count,
            'correction': correction,
            'next_offset': next_offset,
        }
