// Этот исходник компилируется в app.js, который подключён в index.html.
// Flask передаёт браузеру короткие данные для сетки и все поля для окна автомобиля.
export type Listing = {
    id: number;
    brand: string;
    model: string;
    model_year: number;
    milage: number;
    price: number;
    attributes: [string, string][];
    photo: string | null;
};

// Приводит пользовательский ввод и названия в каталоге к одинаковой записи.
export function normalize(text: string): string {
    // Убираем разницу в регистре и разделителях. Например, «330 i» превращается в «330i».
    return text.toLowerCase().replace(/[^\p{L}\d]+/gu, ' ').trim()
        .replace(/\b(\d{1,3}) ([a-z])\b/g, '$1$2');
}

// Расстояние Дамерау — Левенштейна с перестановками соседних букв (OSA).
export function editDistance(a: string, b: string): number {
    // grid[i][j] хранит минимальное число правок для первых i символов a и j символов b.
    // Чтобы из пустой строки получить первые j символов b, нужно j вставок.
    const grid = Array.from({length: a.length + 1}, (_, i) => [i]);
    grid[0] = Array.from({length: b.length + 1}, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
        for (let j = 1; j <= b.length; j++) {
            // Сравниваем удаление, вставку и замену. Совпадающие символы стоят ноль правок.
            grid[i][j] = Math.min(grid[i - 1][j] + 1, grid[i][j - 1] + 1,
                grid[i - 1][j - 1] + Number(a[i - 1] !== b[j - 1]));
            // Перестановка соседей считается одной правкой. Например, bwm → bmw.
            if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
                grid[i][j] = Math.min(grid[i][j], grid[i - 2][j - 2] + 1);
            }
        }
    }
    return grid[a.length][b.length];
}

// Готовит каталог для поиска и возвращает функцию, которую вызываем при каждом вводе.
export function buildSearch(cars: Listing[]) {
    // Готовим слова для сравнения один раз и сохраняем исходное написание марок для подсказок.
    const index = cars.map(car => ({car, words: normalize(`${car.brand} ${car.model}`).split(' ')}));
    const brands = new Map(cars.map(car => [normalize(car.brand), car.brand]));

    // Возвращает найденные карточки и, при однозначном исправлении, текст подсказки.
    return (query: string) => {
        const normalized = normalize(query);
        if (!normalized) return {cars: query.trim() ? [] : cars, correction: ''};
        const terms = normalized.split(' ');
        // Полный год и буквенно-цифровой код модели ищем целиком. Для обычных слов подходит начало слова.
        const exact = (term: string, item: typeof index[number]) => /^\d{4}$/.test(term)
            ? Number(term) === item.car.model_year
            : item.words.some(word => /[a-z]\d|\d[a-z]/.test(term) ? word === term : word.startsWith(term))
                || /^\d{1,3}$/.test(term) && String(item.car.model_year).startsWith(term);

        const matches = index.filter(item => terms.every(term => exact(term, item)));
        if (matches.length) return {cars: matches.map(item => item.car), correction: ''};

        // Если совпадений нет, проверяем опечатки в словах. Запоминаем расстояния для повторяющихся слов.
        const distances = new Map<string, number>();
        let bestScore = Infinity;
        const found: Listing[] = [];
        const corrections = new Set<string>();
        for (const item of index) {
            let score = 0;
            const corrected: string[] = [];
            for (const term of terms) {
                if (exact(term, item)) { corrected.push(brands.get(term) ?? term); continue; }
                let bestWord = '';
                // Допускаем одну правку для слов длиной 3–4 буквы и две для более длинных.
                let bestDistance = term.length < 5 ? 2 : 3;
                if (/^\p{L}{3,}$/u.test(term)) {
                    for (const word of item.words) {
                        if (!/^\p{L}{3,}$/u.test(word) || Math.abs(term.length - word.length) >= bestDistance) continue;
                        const key = `${term}:${word}`;
                        const distance = distances.get(key) ?? editDistance(term, word);
                        distances.set(key, distance);
                        if (distance < bestDistance) { bestDistance = distance; bestWord = word; }
                    }
                }
                if (!bestWord) { score = Infinity; break; }
                score += bestDistance;
                corrected.push(brands.get(bestWord) ?? bestWord);
            }
            // Берём объявления с наименьшей суммой правок. Предел для всего запроса — две правки.
            if (score > 2 || score > bestScore) continue;
            if (score < bestScore) { found.length = 0; corrections.clear(); bestScore = score; }
            found.push(item.car);
            corrections.add(corrected.join(' '));
        }
        // Подсказку с исправлением показываем, когда все лучшие совпадения дают один вариант.
        return {cars: found, correction: corrections.size === 1 ? [...corrections][0] : ''};
    };
}

type Estimate = {predicted: number; deviation: number; verdict: string; label: string};
const labels: Record<string, string> = {
    brand: 'Марка', model: 'Модель', model_year: 'Год выпуска', milage: 'Пробег',
    fuel_type: 'Топливо', engine: 'Двигатель', transmission: 'Коробка передач',
    ext_col: 'Цвет кузова', int_col: 'Цвет салона', accident: 'История ДТП',
    clean_title: 'Статус документов', price: 'Цена продавца',
};

// Находит элемент по id. Тип T уточняет, например, что нам нужен input или dialog.
function element<T extends HTMLElement = HTMLElement>(id: string): T {
    return document.getElementById(id) as T;
}

const cars: Listing[] = JSON.parse(element('catalog-data').textContent ?? '[]');
const search = buildSearch(cars);
const input = element<HTMLInputElement>('search');
const sort = element<HTMLSelectElement>('sort');
const filterForm = element<HTMLFormElement>('filter-form');
const filterDialog = element<HTMLDialogElement>('filter-panel');
const brandSearch = element<HTMLInputElement>('brand-search');
const brandSuggestions = element('filter-brands');
const brandNames: Record<string, string> = {Land: 'Land Rover', Aston: 'Aston Martin', Alfa: 'Alfa Romeo'};
const brands = [...new Set(cars.map(car => brandNames[car.brand] ?? car.brand))].sort((a, b) => a.localeCompare(b));
const list = element('listings');
const dialog = element<HTMLDialogElement>('detail');
const analyze = element<HTMLButtonElement>('analyze');
const more = element<HTMLButtonElement>('show-more');
const result = element('estimate');
const status = element('estimate-status');
const template = element<HTMLTemplateElement>('listing-row');
const usd = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD', maximumFractionDigits: 0});
const number = new Intl.NumberFormat('ru-RU');
const percent = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});
const pageSize = 24;
let visible = pageSize;
let selected: Listing | undefined;
let request: AbortController | undefined;
let appliedFilters = new FormData();
const rangeFields = ['price', 'model_year', 'milage'] as const;
const categories = ['fuel', 'gearbox', 'color', 'accident'] as const;
const rangeLabels = {price: 'Цена', model_year: 'Год выпуска', milage: 'Пробег'};
const fuelLabels: Record<string, string> = {
    'Gasoline': 'Бензин', 'Diesel': 'Дизель', 'Hybrid': 'Гибрид',
    'Plug-In Hybrid': 'Подключаемый гибрид', 'E85 Flex Fuel': 'Бензин / E85', 'Electric': 'Электро',
};
const colorNames: [RegExp, string][] = [
    [/black|ebony|obsidian/i, 'Чёрный'], [/white|bianco|wind chill/i, 'Белый'],
    [/silver/i, 'Серебристый'], [/gr[ae]y|slate|satin steel/i, 'Серый'],
    [/blue|\bblu\b|blueprint/i, 'Синий'], [/red|rosso|scarlet|maroon|sangria|ember/i, 'Красный'],
    [/green|dark moss/i, 'Зелёный'], [/beige|\btan\b/i, 'Бежевый'],
    [/orange|mango/i, 'Оранжевый'], [/brown/i, 'Коричневый'], [/gold/i, 'Золотистый'],
    [/yellow|hellayella/i, 'Жёлтый'], [/purple|plum/i, 'Фиолетовый'],
];

// Убирает обозначения пропуска, которые встречаются в исходных полях CSV.
function known(value: string) {
    return value !== '' && value !== '–' && value !== 'Не указано' && value !== 'not supported';
}

// Сводит разные записи о коробке к понятным типам. Неясные значения оставляет отдельной группой.
function gearboxType(value: string) {
    if (/cvt/i.test(value)) return 'Вариатор';
    if (/auto-shift/i.test(value)) return 'Робот';
    if (/\bM\/T\b|manual/i.test(value)) return 'Механика';
    if (/dual shift/i.test(value)) return 'Автомат с ручным режимом';
    if (/\bA\/T\b|automatic/i.test(value)) return 'Автомат';
    return 'Не указано';
}

// Готовит короткие значения для фильтра. В карточке остаются исходные поля CSV.
function filterDetails(car: Listing) {
    const data = Object.fromEntries(car.attributes);
    const fuel = known(data.fuel_type) ? (fuelLabels[data.fuel_type] ?? data.fuel_type)
        : /electric/i.test(data.engine) && !/gas/i.test(data.engine) ? 'Электро' : 'Не указано';
    const color = known(data.ext_col) ? (colorNames.find(([rule]) => rule.test(data.ext_col))?.[1] ?? 'Другой цвет') : 'Не указано';
    let accident = 'Не указано';
    if (data.accident === 'None reported') accident = 'Нет записей';
    if (data.accident === 'At least 1 accident or damage reported') accident = 'Есть запись';
    return {fuel, gearbox: gearboxType(data.transmission), color, accident};
}

const carFilters = new Map(cars.map(car => [car.id, filterDetails(car)]));

// Заполняет выпадающие списки по данным каталога.
function fillFilterOptions() {
    for (const category of categories) {
        const values = [...new Set([...carFilters.values()].map(car => car[category]))].sort((a, b) => a.localeCompare(b, 'ru'));
        for (const value of values) element<HTMLSelectElement>(`filter-${category}`).add(new Option(value, value));
    }
}

// Показывает под полем марки, в названии которых встречается введённый текст.
function showMatchingBrands() {
    const query = brandSearch.value.trim().toLowerCase();
    const matches = query ? brands.filter(brand => brand.toLowerCase().includes(query)) : [];
    brandSuggestions.replaceChildren();
    brandSuggestions.hidden = matches.length === 0;
    element('brands-empty').hidden = !query || matches.length > 0;
    for (const brand of matches) {
        const row = document.createElement('li');
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = brand;
        // Выбор подставляет полное название и убирает подсказки.
        button.addEventListener('click', () => {
            brandSearch.value = brand;
            brandSuggestions.hidden = true;
            brandSearch.focus();
        });
        row.append(button);
        brandSuggestions.append(row);
    }
}

// Пустая граница означает, что по этой стороне диапазон не ограничен.
function readRanges(data: FormData) {
    return rangeFields.map(field => {
        const min = data.get(`${field}-min`);
        const max = data.get(`${field}-max`);
        return {field, min: min ? Number(min) : -Infinity, max: max ? Number(max) : Infinity};
    });
}

// Фильтр марки ищет по части названия. Остальные условия проверяются вместе с ним.
function filterListings(listings: Listing[]) {
    const brandQuery = String(appliedFilters.get('brand') ?? '').trim().toLowerCase();
    const ranges = readRanges(appliedFilters);
    const options = categories.map(name => ({name, value: appliedFilters.get(name)}));
    return listings.filter(car => {
        const details = carFilters.get(car.id)!;
        const brand = (brandNames[car.brand] ?? car.brand).toLowerCase();
        return brand.includes(brandQuery)
            && ranges.every(({field, min, max}) => car[field] >= min && car[field] <= max)
            && options.every(({name, value}) => !value || details[name] === value);
    });
}


// Заполняет всплывающее окно данными одной машины и открывает его.
function showCar(car: Listing) {
    // При открытии карточки сбрасываем оценку предыдущей машины и заполняем данные выбранной.
    selected = car;
    result.hidden = true;
    status.textContent = '';
    analyze.disabled = false;
    analyze.textContent = 'Проанализировать';
    element('car-title').textContent = `${car.brand} ${car.model}`;
    element('car-meta').textContent = `${car.model_year} год · ${number.format(car.milage)} миль`;
    element('asking-price').textContent = usd.format(car.price);

    const picture = element<HTMLImageElement>('car-photo');
    element('photo-panel').hidden = !car.photo;
    if (car.photo) {
        picture.src = `/photos/${car.photo}.jpg`;
        picture.alt = `Фото модели ${car.brand} ${car.model}`;
    } else {
        picture.removeAttribute('src');
    }

    const rows = car.attributes.map(([field, value]) => {
        // Превращаем каждую пару «колонка — значение» из CSV в строку характеристик.
        const row = document.createElement('div');
        const title = document.createElement('dt');
        const text = document.createElement('dd');
        title.textContent = Object.hasOwn(labels, field) ? labels[field] : field;
        text.textContent = field === 'price' ? usd.format(car.price)
            : field === 'milage' ? `${number.format(car.milage)} миль` : value;
        row.append(title, text);
        return row;
    });
    element('specs').replaceChildren(...rows);
    dialog.showModal();
    dialog.scrollTop = 0;
}

// Упорядочивает копию списка, чтобы вариант «По умолчанию» возвращал исходный порядок.
function sortListings(listings: Listing[]) {
    const [field, direction] = sort.value.split(':');
    if (field !== 'price' && field !== 'model_year' && field !== 'milage') return listings;
    const order = direction === 'asc' ? 1 : -1;
    return [...listings].sort((a, b) => order * (a[field] - b[field]));
}

// Заново строит видимую часть сетки по текущему запросу и обновляет счётчик.
function renderList() {
    const found = search(input.value);
    const filtered = filterListings(found.cars);
    element('match-count').textContent = `${number.format(filtered.length)} из ${number.format(cars.length)}`;
    element('empty-list').hidden = filtered.length > 0;
    element('correction').hidden = !found.correction;
    element('correction').textContent = found.correction ? `Возможно, вы имели в виду ${found.correction}` : '';
    more.hidden = filtered.length <= visible;

    // Сортируем всю выдачу перед тем, как взять очередную порцию карточек.
    const rows = sortListings(filtered).slice(0, visible).map(car => {
        const row = template.content.cloneNode(true) as DocumentFragment;
        const thumbnail = row.querySelector('img')!;
        if (car.photo) {
            thumbnail.src = `/photos/${car.photo}.jpg`;
            thumbnail.hidden = false;
            // Если JPEG не открылся, под ним остаётся надпись «Фото нет».
            thumbnail.addEventListener('error', () => { thumbnail.hidden = true; });
        }
        row.querySelector('strong')!.textContent = `${car.brand} ${car.model}`;
        row.querySelector('small')!.textContent = `${car.model_year} · ${number.format(car.milage)} миль`;
        row.querySelector('.listing-price')!.textContent = usd.format(car.price);
        row.querySelector('button')!.addEventListener('click', () => showCar(car));
        return row;
    });
    list.replaceChildren(...rows);
}

// Запрашивает оценку у Flask и управляет состояниями загрузки, результата и ошибки.
async function estimatePrice() {
    if (!selected) return;
    const active = new AbortController();
    request = active;
    analyze.disabled = true;
    analyze.textContent = 'Считаем прогноз…';
    status.textContent = 'Рассчитываем оценку цены.';
    result.hidden = true;
    try {
        // Передаём Flask номер объявления. Цена и характеристики берутся из CSV на сервере.
        const response = await fetch(`/api/estimate/${selected.id}`, {signal: active.signal});
        if (!response.ok) throw new Error('Ошибка расчёта');
        const data: Estimate = await response.json();
        if (active.signal.aborted) return;
        // CSS использует verdict для цвета, а текст и числа берём из ответа сервера.
        result.dataset.verdict = data.verdict;
        element('verdict').textContent = data.label;
        element('prediction').textContent = usd.format(data.predicted);
        const difference = percent.format(Math.abs(data.deviation));
        element('deviation').textContent = Math.abs(data.deviation) < 0.05
            ? 'Цена совпадает с прогнозом'
            : `Цена продавца на ${difference}% ${data.deviation > 0 ? 'выше' : 'ниже'} прогноза`;
        result.hidden = false;
        status.textContent = '';
    } catch {
        if (!active.signal.aborted) status.textContent = 'Не удалось рассчитать цену. Попробуйте ещё раз.';
    } finally {
        if (!active.signal.aborted) {
            analyze.disabled = false;
            analyze.textContent = 'Проанализировать';
        }
    }
}

// При изменении запроса, порядка или фильтра показываем первую порцию карточек.
function resetSearch() {
    visible = pageSize;
    renderList();
}

// Клик за границами окна закрывает его, клик внутри оставляет открытым.
dialog.addEventListener('click', event => {
    const bounds = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom)) dialog.close();
});
// Если окно закрыли во время расчёта, браузер отменяет ожидание ответа.
dialog.addEventListener('close', () => { if (!dialog.open) request?.abort(); });
// Если крупное фото не загрузилось, скрываем пустое место в окне.
element('car-photo').addEventListener('error', () => { element('photo-panel').hidden = true; });
analyze.addEventListener('click', estimatePrice);
input.addEventListener('input', resetSearch);
sort.addEventListener('change', resetSearch);
// Открываем форму поверх каталога. Escape или «Закрыть» закрывает обычный HTML-диалог.
element('open-filter').addEventListener('click', () => filterDialog.showModal());
brandSearch.addEventListener('input', showMatchingBrands);
// Стрелка вниз переводит фокус на первую подсказку. Enter выбирает её прямо из поля.
brandSearch.addEventListener('keydown', event => {
    const first = brandSuggestions.hidden ? null : brandSuggestions.querySelector('button');
    if (!first) return;
    if (event.key === 'ArrowDown') { event.preventDefault(); first.focus(); }
    if (event.key === 'Enter') { event.preventDefault(); first.click(); }
});

// Применяем настройки после проверки диапазонов и возвращаемся к результатам.
filterForm.addEventListener('submit', event => {
    event.preventDefault();
    const settings = new FormData(filterForm);
    const invalid = readRanges(settings).find(({min, max}) => min > max);
    const error = element('filter-error');
    error.hidden = !invalid;
    if (invalid) {
        error.textContent = `${rangeLabels[invalid.field]} — значение «От» должно быть меньше или равно «До».`;
        return;
    }
    appliedFilters = settings;
    resetSearch();
    filterDialog.close();
});

// Сброс очищает форму и действующий фильтр. Выбранная сортировка сохраняется.
filterForm.addEventListener('reset', () => {
    appliedFilters = new FormData();
    brandSearch.value = '';
    showMatchingBrands();
    element('filter-error').hidden = true;
    resetSearch();
});
// После загрузки следующей порции переводим фокус на первую новую карточку.
more.addEventListener('click', () => {
    const firstNewCard = visible;
    visible += pageSize;
    renderList();
    list.querySelectorAll<HTMLButtonElement>('button')[firstNewCard]?.focus();
});
// Кнопки с примерами подставляют готовый запрос в обычное поле поиска.
for (const example of document.querySelectorAll<HTMLButtonElement>('[data-query]')) {
    example.addEventListener('click', () => {
        input.value = example.dataset.query ?? '';
        input.focus();
        resetSearch();
    });
}
fillFilterOptions();
renderList();

