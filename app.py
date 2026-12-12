import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import joblib
import numpy as np
import pandas as pd
from flask import Flask, abort, jsonify, render_template, send_file, send_from_directory

ROOT = Path(__file__).resolve().parent
PHOTOS = ROOT / 'photos.zip'
MISSING = 'Не указано'
app = Flask('app', template_folder='.', static_folder=None)


# Читает тестовые строки CSV и возвращает данные для модели, карточки и номера фотографий.
def load_catalog():
    raw = pd.read_csv(ROOT / 'used_cars.csv', dtype=str, encoding='utf-8-sig')
    # Воспроизводим порядок тестовой выборки из ноутбука: seed 42, доля 20%.
    test_size = int(np.ceil(len(raw) * 0.20))
    test_rows = np.random.RandomState(42).permutation(len(raw))[:test_size]
    raw = raw.iloc[test_rows]
    cars = raw.copy()

    # Приводим данные к тому же виду, что при обучении модели в ноутбуке.
    cars['price'] = cars['price'].str.replace(',', '').str.replace('$', '').astype(int)
    cars['milage'] = cars['milage'].str.replace(',', '').str.replace('mi.', '').astype(int)
    cars['model_year'] = cars['model_year'].astype(int)
    cars = cars.replace(['–', 'not supported'], np.nan)
    engine = cars['engine'].astype(str).str.lower()
    electric = engine.str.contains('electric') & ~engine.str.contains('gas')
    cars.loc[cars['fuel_type'].isna() & electric, 'fuel_type'] = 'Electric'
    text = cars.select_dtypes(exclude='number').columns
    cars[text] = cars[text].fillna(MISSING)
    cars['power_hp'] = engine.str.extract(r'(\d+(?:\.\d+)?)\s*hp\b', expand=False).astype(float)

    summary = ['brand', 'model', 'model_year', 'milage', 'price']
    cards = cars[summary].rename_axis('id').reset_index().to_dict('records')
    with ZipFile(PHOTOS) as archive:
        images = json.loads(archive.read('index.json'))
    for card in cards:
        # В карточке показываем исходные поля CSV. Фото ищем по марке, модели и году.
        card['attributes'] = list(raw.loc[card['id']].fillna(MISSING).items())
        key = '|'.join(str(card[column]) for column in ('brand', 'model', 'model_year'))
        card['photo'] = images['models'].get(key)
    return cars, cards, set(images['photos'])


# При запуске читаем готовую модель и границы оценки из файла ноутбука.
saved = joblib.load(ROOT / 'intelligent_system_model.joblib')
model = saved['model']
lower, upper = saved['limits']
listings, cards, photo_ids = load_catalog()


# Открывает главную страницу и передаёт готовый список карточек в HTML-шаблон.
def index():
    return render_template('index.html', catalog=cards)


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

    # Выбираем только те колонки, на которых обучена модель. Цена продавца среди них отсутствует.
    asking = int(listings.loc[listing_id, 'price'])
    features = listings.loc[[listing_id], model.feature_names_in_]
    predicted = float(model.predict(features)[0])

    # Внутри границ из файла модели цена считается средней.
    if asking < predicted * lower:
        verdict, label = 'cheap', 'Дешёвая цена'
    elif asking > predicted * upper:
        verdict, label = 'expensive', 'Дорогая цена'
    else:
        verdict, label = 'fair', 'Средняя цена'

    return jsonify(predicted=predicted, deviation=(asking / predicted - 1) * 100,
                   verdict=verdict, label=label)


# Связываем адреса сайта с обычными функциями Python.
app.add_url_rule('/', view_func=index)
app.add_url_rule('/assets/<any(app.js,style.css):name>', view_func=assets)
app.add_url_rule('/photos/<int:photo_id>.jpg', view_func=photo)
app.add_url_rule('/api/estimate/<int:listing_id>', view_func=estimate)
