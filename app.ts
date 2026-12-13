// Этот исходник компилируется в app.js, который подключён в index.html.
// Запрашивает карточки у Flask и показывает их в браузере.
type Listing = {
    id: number;
    brand: string;
    model: string;
    model_year: number;
    milage: number;
    price: number;
    photo: string | null;
};
type CarDetails = Listing & {
    attributes: [string, string][];
};

type CatalogPage = {
    items: Listing[];
    total: number;
    matched: number;
    correction: string;
    next_offset: number | null;
};

type Estimate = {
    predicted: number;
    lower_price: number;
    upper_price: number;
    deviation: number;
    verdict: string;
    label: string;
};

const labels: Record<string, string> = {
    brand: 'Марка',
    model: 'Модель',
    model_year: 'Год выпуска',
    milage: 'Пробег',
    fuel_type: 'Топливо',
    engine: 'Двигатель',
    transmission: 'Коробка передач',
    ext_col: 'Цвет кузова',
    int_col: 'Цвет салона',
    accident: 'История ДТП',
    clean_title: 'Статус документов',
    price: 'Цена продавца',
};

// Находит элемент по id. Тип T уточняет, например, что нам нужен input или dialog.
function element<T extends HTMLElement = HTMLElement>(id: string): T {
    return document.getElementById(id) as T;
}

const filterData = element('filter-data').textContent ?? '{}';
const filterOptions: Record<string, string[]> = JSON.parse(filterData);
const input = element<HTMLInputElement>('search');
const sort = element<HTMLSelectElement>('sort');
const filterForm = element<HTMLFormElement>('filter-form');
const filterDialog = element<HTMLDialogElement>('filter-panel');
const brandSearch = element<HTMLInputElement>('brand-search');
const brandSuggestions = element('filter-brands');
const brandStatus = element('brands-empty');
const list = element('listings');
const dialog = element<HTMLDialogElement>('detail');
const analyze = element<HTMLButtonElement>('analyze');
const more = element<HTMLButtonElement>('show-more');
const result = element('estimate');
const status = element('estimate-status');
const template = element<HTMLTemplateElement>('listing-row');
const usd = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0,
});
const number = new Intl.NumberFormat('ru-RU');
const percent = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 1});
let selected: CarDetails | undefined;
let estimateRequest: AbortController | undefined;
let catalogRequest: AbortController | undefined;
let detailsRequest: AbortController | undefined;
let brandRequest: AbortController | undefined;
let searchTimer: number | undefined;
let nextOffset: number | null = 0;
let appliedFilters = new FormData();
const rangeFields = ['price', 'model_year', 'milage'] as const;
const categories = ['fuel', 'gearbox', 'color', 'accident'] as const;
const rangeLabels = {
    price: 'Цена',
    model_year: 'Год выпуска',
    milage: 'Пробег',
};

// Заполняет списки фильтра вариантами, которые сформировал сервер.
function fillFilterOptions() {
    for (const category of categories) {
        const select = element<HTMLSelectElement>(`filter-${category}`);
        const values = [...filterOptions[category]].sort((a, b) => a.localeCompare(b, 'ru'));
        for (const value of values) {
            select.add(new Option(value, value));
        }
    }
}

// Запрашивает подсказки у Flask и показывает их под полем «Марка».
async function loadBrandSuggestions() {
    brandRequest?.abort();
    brandSuggestions.replaceChildren();
    brandSuggestions.hidden = true;
    brandStatus.hidden = true;

    const query = brandSearch.value.trim();
    if (!query) {
        return;
    }

    // Устаревший запрос не должен менять подсказки после нового ввода.
    const active = new AbortController();
    brandRequest = active;
    const parameters = new URLSearchParams({q: query});
    let matches: string[];
    try {
        const response = await fetch(`/api/brands?${parameters}`, {signal: active.signal});
        if (!response.ok) {
            throw new Error('Ошибка загрузки марок');
        }
        matches = await response.json();
    } catch {
        if (!active.signal.aborted) {
            brandStatus.textContent = 'Не удалось загрузить марки.';
            brandStatus.hidden = false;
        }
        return;
    }

    if (active.signal.aborted) {
        return;
    }
    if (matches.length === 0) {
        brandStatus.textContent = 'Марки не найдены.';
        brandStatus.hidden = false;
        return;
    }

    brandSuggestions.hidden = false;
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
        const minInput = data.get(`${field}-min`);
        const maxInput = data.get(`${field}-max`);
        const min = minInput ? Number(minInput) : -Infinity;
        const max = maxInput ? Number(maxInput) : Infinity;
        return {field, min, max};
    });
}

// Заполняет всплывающее окно данными одной машины и открывает его.
function showCar(car: CarDetails) {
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
        if (field === 'price') {
            text.textContent = usd.format(car.price);
        } else if (field === 'milage') {
            text.textContent = `${number.format(car.milage)} миль`;
        } else {
            text.textContent = value;
        }
        row.append(title, text);
        return row;
    });
    element('specs').replaceChildren(...rows);
    dialog.showModal();
    dialog.scrollTop = 0;
}

// Показывает состояние загрузки и ошибки рядом с выдачей.
function catalogStatus(message: string) {
    const output = element('catalog-status');
    output.textContent = message;
    output.hidden = !message;
}

// Получает полные характеристики только для выбранного объявления.
async function openCar(id: number) {
    detailsRequest?.abort();
    const active = new AbortController();
    detailsRequest = active;
    catalogStatus('Загружаем характеристики…');
    try {
        const response = await fetch(`/api/catalog/${id}`, {signal: active.signal});
        if (!response.ok) {
            throw new Error('Ошибка загрузки карточки');
        }
        const car: CarDetails = await response.json();
        if (!active.signal.aborted) {
            catalogStatus('');
            showCar(car);
        }
    } catch {
        if (!active.signal.aborted) {
            catalogStatus('Не удалось открыть карточку. Нажмите на неё ещё раз.');
        }
    }
}

// Заполняет карточку в сетке краткими данными из результата поиска.
function listingRow(car: Listing) {
    const row = template.content.cloneNode(true) as DocumentFragment;
    const thumbnail = row.querySelector('img')!;
    if (car.photo) {
        thumbnail.src = `/photos/${car.photo}.jpg`;
        thumbnail.hidden = false;
        thumbnail.addEventListener('error', () => {
            thumbnail.hidden = true;
        });
    }
    const title = row.querySelector('strong')!;
    const description = row.querySelector('small')!;
    const price = row.querySelector('.listing-price')!;
    const mileage = number.format(car.milage);
    title.textContent = `${car.brand} ${car.model}`;
    description.textContent = `${car.model_year} · ${mileage} миль`;
    price.textContent = usd.format(car.price);
    row.querySelector('button')!.addEventListener('click', () => openCar(car.id));
    return row;
}

// Передаёт запрос, фильтры и сортировку во Flask. Смещение указывает, с какой карточки продолжить выдачу.
async function loadPage(offset: number) {
    const active = new AbortController();
    catalogRequest = active;
    const parameters = new URLSearchParams({
        q: input.value,
        sort: sort.value,
        offset: String(offset),
    });
    appliedFilters.forEach((value, key) => {
        if (typeof value === 'string' && value) {
            parameters.set(key, value);
        }
    });
    catalogStatus('Загружаем объявления…');
    more.disabled = true;
    try {
        const response = await fetch(`/api/catalog?${parameters}`, {signal: active.signal});
        if (!response.ok) {
            throw new Error('Ошибка загрузки каталога');
        }
        const page: CatalogPage = await response.json();
        if (active.signal.aborted) {
            return;
        }

        nextOffset = page.next_offset;
        const matched = number.format(page.matched);
        const total = number.format(page.total);
        element('match-count').textContent = `${matched} из ${total}`;
        element('empty-list').hidden = page.matched > 0;
        const correction = element('correction');
        correction.hidden = !page.correction;
        correction.textContent = page.correction
            ? `Возможно, вы имели в виду ${page.correction}`
            : '';
        more.hidden = nextOffset === null;
        more.textContent = 'Показать ещё';

        // Первая страница заменяет выдачу, следующие добавляются к уже показанным карточкам.
        const rows = page.items.map(listingRow);
        if (offset > 0) {
            const firstNewCard = rows[0]?.querySelector('button');
            list.append(...rows);
            firstNewCard?.focus();
        } else {
            list.replaceChildren(...rows);
        }
        catalogStatus('');
    } catch {
        if (active.signal.aborted) {
            return;
        }
        catalogStatus('Не удалось загрузить объявления. Попробуйте ещё раз.');
        nextOffset = offset;
        more.textContent = 'Повторить';
        more.hidden = false;
    } finally {
        if (!active.signal.aborted) {
            more.disabled = false;
        }
    }
}

// Запрашивает оценку у Flask и управляет состояниями загрузки, результата и ошибки.
async function estimatePrice() {
    if (!selected) {
        return;
    }
    const active = new AbortController();
    estimateRequest = active;
    analyze.disabled = true;
    analyze.textContent = 'Считаем прогноз…';
    status.textContent = 'Рассчитываем оценку цены.';
    result.hidden = true;
    try {
        // Передаём Flask номер объявления. Цена и характеристики берутся из CSV на сервере.
        const response = await fetch(`/api/estimate/${selected.id}`, {signal: active.signal});
        if (!response.ok) {
            throw new Error('Ошибка расчёта');
        }
        const data: Estimate = await response.json();
        if (active.signal.aborted) {
            return;
        }

        // CSS использует verdict для цвета, а текст и числа берём из ответа сервера.
        result.dataset.verdict = data.verdict;
        element('verdict').textContent = data.label;
        element('prediction').textContent = usd.format(data.predicted);
        element('price-range').textContent = `${usd.format(data.lower_price)} – ${usd.format(data.upper_price)}`;
        // Границы рыночной цены находятся на 25% и 75% длины шкалы.
        const range = data.upper_price - data.lower_price;
        const position = 25 + 50 * (selected.price - data.lower_price) / range;
        result.style.setProperty('--seller-position', `${position}%`);
        const deviation = element('deviation');
        const difference = Math.abs(data.deviation);
        if (difference < 0.05) {
            deviation.textContent = 'Цена совпадает с прогнозом';
        } else {
            const direction = data.deviation > 0 ? 'выше' : 'ниже';
            const displayedPercent = percent.format(difference);
            deviation.textContent = `Цена продавца на ${displayedPercent}% ${direction} прогноза`;
        }
        result.hidden = false;
        status.textContent = '';
    } catch {
        if (!active.signal.aborted) {
            status.textContent = 'Не удалось рассчитать цену. Попробуйте ещё раз.';
        }
    } finally {
        if (!active.signal.aborted) {
            analyze.disabled = false;
            analyze.textContent = 'Проанализировать';
        }
    }
}

// При смене запроса, сортировки или фильтра отменяет старую выдачу и начинает с первой страницы.
function resetSearch(delay = 0) {
    window.clearTimeout(searchTimer);
    catalogRequest?.abort();
    detailsRequest?.abort();
    nextOffset = null;
    list.replaceChildren();
    more.hidden = true;
    element('empty-list').hidden = true;
    element('correction').hidden = true;
    if (delay > 0) {
        searchTimer = window.setTimeout(() => loadPage(0), delay);
    } else {
        void loadPage(0);
    }
}

// Клик за границами окна закрывает его, клик внутри оставляет открытым.
dialog.addEventListener('click', event => {
    if (event.target !== dialog) {
        return;
    }
    const bounds = dialog.getBoundingClientRect();
    const outsideWidth = event.clientX < bounds.left || event.clientX > bounds.right;
    const outsideHeight = event.clientY < bounds.top || event.clientY > bounds.bottom;
    if (outsideWidth || outsideHeight) {
        dialog.close();
    }
});
// Если окно закрыли во время расчёта, браузер отменяет ожидание ответа.
dialog.addEventListener('close', () => {
    if (!dialog.open) {
        estimateRequest?.abort();
    }
});
// Если крупное фото не загрузилось, скрываем пустое место в окне.
element('car-photo').addEventListener('error', () => {
    element('photo-panel').hidden = true;
});
analyze.addEventListener('click', estimatePrice);
input.addEventListener('input', () => resetSearch(150));
sort.addEventListener('change', () => resetSearch());
// Открываем форму поверх каталога. Escape или «Закрыть» закрывает обычный HTML-диалог.
element('open-filter').addEventListener('click', () => filterDialog.showModal());
brandSearch.addEventListener('input', loadBrandSuggestions);
// Стрелка вниз переводит фокус на первую подсказку. Enter выбирает её прямо из поля.
brandSearch.addEventListener('keydown', event => {
    const firstSuggestion = brandSuggestions.querySelector('button');
    if (brandSuggestions.hidden || !firstSuggestion) {
        return;
    }
    if (event.key === 'ArrowDown') {
        event.preventDefault();
        firstSuggestion.focus();
    } else if (event.key === 'Enter') {
        event.preventDefault();
        firstSuggestion.click();
    }
});

// Применяем настройки после проверки диапазонов и возвращаемся к результатам.
filterForm.addEventListener('submit', event => {
    event.preventDefault();
    const settings = new FormData(filterForm);
    const ranges = readRanges(settings);
    const invalid = ranges.find(range => range.min > range.max);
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
    void loadBrandSuggestions();
    element('filter-error').hidden = true;
    resetSearch();
});
// Кнопка запрашивает следующую порцию или повторяет запрос после ошибки.
more.addEventListener('click', () => {
    if (nextOffset !== null) {
        void loadPage(nextOffset);
    }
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
resetSearch();

export {};
