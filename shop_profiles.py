"""Transient details for externally discovered rental shops.

A signed, short-lived copy of the current public search result travels in a POST
body only. It is not a stored shop, a booking capability, or a provider lookup.
"""
from math import isfinite
import re
from urllib.parse import urlencode, urlsplit
from flask import current_app, render_template, request
from itsdangerous import URLSafeTimedSerializer, BadSignature

SOURCES = {'google': 'Google Maps', 'openstreetmap': 'OpenStreetMap', 'overture': 'Overture Maps / Meta'}
MAX_AGE = 900


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='quickrent-directory-profile-v1')


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ''


def _number(value, low, high):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if isfinite(value) and low <= value <= high else None
    except (ValueError, TypeError, OverflowError):
        return None


def _website(value):
    value = _text(value, 1000)
    try:
        url = urlsplit(value)
        if (url.scheme in ('https', 'http') and url.hostname and
                url.username is None and url.password is None and not re.search(r'\s', value)):
            return value
    except ValueError:
        pass
    return ''


def public_profile(row):
    if not isinstance(row, dict) or row.get('source') not in SOURCES:
        return None
    name = _text(row.get('name'), 200)
    if not name:
        return None
    phone = _text(row.get('phone'), 32)
    place_id = _text(row.get('place_id'), 256)
    sources = row.get('attributions') or []
    return {
        'name': name, 'source': row['source'],
        'kind': _text(row.get('kind'), 80) or 'Vehicle rental',
        'address': _text(row.get('address'), 400),
        'area': _text(row.get('area'), 200),
        'lat': _number(row.get('lat'), -90, 90), 'lng': _number(row.get('lng'), -180, 180),
        'rating': _number(row.get('rating'), 0, 5),
        'review_count': _number(row.get('review_count'), 0, 10000000),
        'open_now': row.get('open_now') if isinstance(row.get('open_now'), bool) else None,
        'phone': phone if re.fullmatch(r'\+?\d{7,15}', phone) else '',
        'website': _website(row.get('website')),
        'place_id': place_id if re.fullmatch(r'[A-Za-z0-9_-]{1,256}', place_id) else '',
        'attributions': [_text(a, 150) for a in sources[:8] if isinstance(a, str)] if isinstance(sources, list) else [],
    }


def attach_profile_token(row):
    result = dict(row)
    profile = public_profile(row)
    if profile and current_app.secret_key:
        # Never encode exact user location, distance, account IDs, pricing,
        # booking state or unpublished inventory into the directory token.
        result['profile_token'] = _serializer().dumps(profile)
    return result


def register_shop_profile_route(app):
    @app.route('/customer/shop-details', methods=['GET', 'POST'])
    def directory_shop_details():
        shop = None
        if request.method == 'POST' and (request.content_length or 0) <= 20000:
            token = request.form.get('profile_token', '')
            if token and len(token) <= 12000:
                try:
                    shop = public_profile(_serializer().loads(token, max_age=MAX_AGE))
                except BadSignature:
                    pass
        if shop is None:
            return render_template('customer/directory_shop.html', shop=None), 400 if request.method == 'POST' else 200
        # Area-level directory records must never become a precise shop pin.
        precise = not shop['area'] and shop['lat'] is not None and shop['lng'] is not None
        destination = (f"{shop['lat']},{shop['lng']}" if precise else
                       ', '.join(filter(None, (shop['name'], shop['address'] or shop['area']))))
        target = {'api': '1', 'destination': destination}
        if shop['source'] == 'google' and shop['place_id']:
            target['destination_place_id'] = shop['place_id']
        maps_url = 'https://www.google.com/maps/dir/?' + urlencode(target)
        return render_template('customer/directory_shop.html', shop=shop, source_label=SOURCES[shop['source']],
                               maps_url=maps_url, precise=precise)
