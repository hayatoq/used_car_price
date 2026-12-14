import json
import sys
from datetime import date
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

from sklearn.model_selection import train_test_split

sys.dont_write_bytecode = True
from catalog import Catalog, FILTER_FIELDS, RANGE_FIELDS, MISSING

ROOT = Path(__file__).resolve().parent
PHOTOS = ROOT / 'photos.zip'
MIN_YEAR = 1886
app = Flask(__name__, template_folder='.', static_folder=None)


def load_catalog():
    source = pd.read_csv(ROOT / 'used_cars.csv', dtype=str, encoding='utf-8-sig')
    # Разбиение должно совпадать с тестовой выборкой в ноутбуке.
    _, test_rows = train_test_split(source, test_size=0.2, random_state=42)
    cars = test_rows.copy()

    cars['price'] = cars['price'].str.replace(',', '').str.removeprefix('$').astype(int)
    cars['milage'] = cars['milage'].str.replace(',', '').str.removesuffix('mi.').astype(int)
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
    for card in cards:
        # Ключ должен совпадать с форматом индекса в photos.zip.
        photo_key = f"{card['brand']}|{card['model']}|{card['model_year']}"
        card['photo'] = images['models'].get(photo_key)
    attributes = test_rows.fillna(MISSING).to_dict('index')
    photo_ids = set(images['photos'])
    return cars, cards, attributes, photo_ids


saved = joblib.load(ROOT / 'intelligent_system_model.joblib')
model = saved['model']
lower, upper = saved['limits']
listings, cards, attributes, photo_ids = load_catalog()
catalog = Catalog(cards, attributes)


def filter_bound(name, default):
    value = request.args.get(name, '')
    if not value:
        return default
    if not value.isascii() or not value.isdecimal() or len(value) > 15:
        abort(400)
    if name.startswith('model_year-') and not (len(value) == 4 and MIN_YEAR <= int(value) <= date.today().year):
        abort(400)
    return int(value)


@app.get('/')
def index():
    return render_template('index.html', filter_options=catalog.options,
                           min_year=MIN_YEAR, max_year=date.today().year)


@app.get('/api/brands')
def brand_suggestions():
    query = request.args.get('q', '').strip()
    if len(query) > 100:
        abort(400)
    return jsonify(catalog.matching_brands(query))


@app.get('/api/catalog')
def catalog_page():
    query = request.args.get('q', '')
    brand = request.args.get('brand', '').strip()
    if len(query) > 100 or len(brand) > 100:
        abort(400)

    sort = request.args.get('sort', '')
    offset = filter_bound('offset', 0)
    ranges = []
    for field in RANGE_FIELDS:
        minimum = filter_bound(f'{field}-min', 0)
        maximum = filter_bound(f'{field}-max', np.inf)
        if minimum > maximum:
            abort(400)
        if minimum or maximum != np.inf:
            ranges.append((field, minimum, maximum))

    categories = {key: request.args[key] for key in FILTER_FIELDS if request.args.get(key)}
    return jsonify(catalog.page(query, sort, offset, brand, categories, ranges))


@app.get('/api/catalog/<int:listing_id>')
def catalog_details(listing_id):
    card = catalog.cards.get(listing_id)
    if card is None:
        abort(404)
    car_attributes = list(attributes[listing_id].items())
    return jsonify(**card, attributes=car_attributes)


@app.get('/assets/<any(brows.js,style.css):name>')
def assets(name):
    return send_from_directory(ROOT, name)


@app.get('/photos/<int:photo_id>.jpg')
def photo(photo_id):
    if str(photo_id) not in photo_ids:
        abort(404)
    with ZipFile(PHOTOS) as archive:
        image = archive.read(f'{photo_id}.jpg')
    return send_file(BytesIO(image), mimetype='image/jpeg', max_age=86400)


@app.get('/api/estimate/<int:listing_id>')
def estimate(listing_id):
    if listing_id not in listings.index:
        abort(404)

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


app.run(port=5052)
