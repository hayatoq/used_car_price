import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import joblib
import numpy as np
import pandas as pd
from flask import (
    Flask,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
    send_from_directory,
)

from catalog import Catalog, FILTER_FIELDS, RANGE_FIELDS, MISSING

ROOT = Path(__file__).resolve().parent
PHOTOS = ROOT / 'photos.zip'
app = Flask('app', template_folder='.', static_folder=None)


# Читает тестовые строки CSV и готовит данные для модели, каталога и карточек.
def load_catalog():
    source = pd.read_csv(ROOT / 'used_cars.csv', dtype=str, encoding='utf-8-sig')
    # Воспроизводим порядок тестовой выборки из ноутбука: seed 42, доля 20%.
    test_size = int(np.ceil(len(source) * 0.20))
    shuffled_indices = np.random.RandomState(42).permutation(len(source))
    test_rows = source.iloc[shuffled_indices[:test_size]]
    cars = test_rows.copy()

    # Приводим данные к тому же виду, что при обучении модели в ноутбуке.
    prices = cars['price'].str.replace(',', '').str.replace('$', '')
    mileages = cars['milage'].str.replace(',', '').str.replace('mi.', '')
    cars['price'] = prices.astype(int)
    cars['milage'] = mileages.astype(int)
    cars['model_year'] = cars['model_year'].astype(int)
    cars = cars.replace(['–', 'not supported'], np.nan)

    engine = cars['engine'].astype(str).str.lower()
    electric_only = engine.str.contains('electric') & ~engine.str.contains('gas')
    missing_fuel = cars['fuel_type'].isna()
    cars.loc[missing_fuel & electric_only, 'fuel_type'] = 'Electric'
    text_columns = cars.select_dtypes(exclude='number').columns
    cars[text_columns] = cars[text_columns].fillna(MISSING)
    power = engine.str.extract(r'(\d+(?:\.\d+)?)\s*hp\b', expand=False)
    cars['power_hp'] = power.astype(float)

    card_columns = ['brand', 'model', 'model_year', 'milage', 'price']
    card_table = cars[card_columns].rename_axis('id').reset_index()
    cards = card_table.to_dict('records')
    with ZipFile(PHOTOS) as archive:
        images = json.loads(archive.read('index.json'))
    photos_by_model = images['models']
    for card in cards:
        # Ключ должен совпадать с форматом индекса в photos.zip.
        photo_key = f"{card['brand']}|{card['model']}|{card['model_year']}"
        card['photo'] = photos_by_model.get(photo_key)
    attributes = test_rows.fillna(MISSING).to_dict('index')
    photo_ids = set(images['photos'])
    return cars, cards, attributes, photo_ids


# При запуске читаем готовую модель и границы оценки из файла ноутбука.
saved = joblib.load(ROOT / 'intelligent_system_model.joblib')
model = saved['model']
lower, upper = saved['limits']
listings, cards, attributes, photo_ids = load_catalog()
catalog = Catalog(cards, attributes)


# Открывает страницу каталога. В HTML передаются только варианты для полей фильтра.
def index():
    return render_template('index.html', filter_options=catalog.options)


# Возвращает марки для подсказок в фильтре.
def brand_suggestions():
    query = request.args.get('q', '').strip()
    if len(query) > 100:
        abort(400)
    return jsonify(catalog.matching_brands(query))


# Читает необязательную целую границу диапазона из запроса браузера.
def filter_bound(name, default):
    value = request.args.get(name, '')
    if not value:
        return default
    if not value.isascii() or not value.isdecimal() or len(value) > 15:
        abort(400)
    return int(value)


# Принимает запрос и фильтры, возвращает одну порцию карточек и общее число совпадений.
def catalog_page():
    query = request.args.get('q', '')
    brand = request.args.get('brand', '').strip()
    if len(query) > 100 or len(brand) > 100:
        abort(400)

    sort = request.args.get('sort', '')
    offset = filter_bound('offset', 0)
    ranges = []
    unlimited = float('inf')
    for field in RANGE_FIELDS:
        minimum = filter_bound(f'{field}-min', 0)
        maximum = filter_bound(f'{field}-max', unlimited)
        if minimum > maximum:
            abort(400)
        if minimum or maximum != unlimited:
            ranges.append((field, minimum, maximum))

    categories = {}
    for field in FILTER_FIELDS:
        value = request.args.get(field)
        if value:
            categories[field] = value

    page = catalog.page(query, sort, offset, brand, categories, ranges)
    return jsonify(page)


# Передаёт все исходные характеристики только при открытии выбранного объявления.
def catalog_details(listing_id):
    card = catalog.cards.get(listing_id)
    if card is None:
        abort(404)
    car_attributes = list(attributes[listing_id].items())
    return jsonify(**card, attributes=car_attributes)


# Отдаёт браузеру app.js и style.css по адресам, которые прописаны в шаблоне.
def assets(name):
    return send_from_directory(ROOT, name)


# Находит JPEG по номеру в photos.zip. Для неизвестного номера возвращает 404.
def photo(photo_id):
    if str(photo_id) not in photo_ids:
        abort(404)
    with ZipFile(PHOTOS) as archive:
        image = archive.read(f'{photo_id}.jpg')
    return send_file(BytesIO(image), mimetype='image/jpeg', max_age=86400)


# По номеру объявления получает прогноз готовой модели и возвращает оценку цены в JSON.
def estimate(listing_id):
    if listing_id not in listings.index:
        abort(404)

    # Берём признаки в том же порядке, в котором их получила модель при обучении.
    asking_price = int(listings.loc[listing_id, 'price'])
    features = listings.loc[[listing_id], model.feature_names_in_]
    predicted_price = float(model.predict(features)[0])

    # Коэффициенты из файла модели задают границы рыночной цены.
    lower_price = predicted_price * lower
    upper_price = predicted_price * upper
    if asking_price < lower_price:
        verdict = 'cheap'
        label = 'Цена ниже рынка'
    elif asking_price > upper_price:
        verdict = 'expensive'
        label = 'Цена выше рынка'
    else:
        verdict = 'fair'
        label = 'Рыночная цена'

    deviation_percent = (asking_price / predicted_price - 1) * 100
    return jsonify(
        predicted=predicted_price,
        lower_price=lower_price,
        upper_price=upper_price,
        deviation=deviation_percent,
        verdict=verdict,
        label=label,
    )


# Связываем адреса сайта с обычными функциями Python.
app.add_url_rule('/', view_func=index)
app.add_url_rule('/assets/<any(app.js,style.css):name>', view_func=assets)
app.add_url_rule('/photos/<int:photo_id>.jpg', view_func=photo)
app.add_url_rule('/api/brands', view_func=brand_suggestions)
app.add_url_rule('/api/catalog', view_func=catalog_page)
app.add_url_rule('/api/catalog/<int:listing_id>', view_func=catalog_details)
app.add_url_rule('/api/estimate/<int:listing_id>', view_func=estimate)
