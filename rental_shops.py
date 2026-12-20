"""Find published QuickRent storefronts. Geocoders only resolve the search origin."""
import requests
from flask import current_app, jsonify, request, url_for

from marketplace import coordinates, distance_km, search_key

RADIUS_KM = 20
HEADERS = {'User-Agent': 'QuickRent/1.0 (https://quickrent.vercel.app/)'}
PHOTON = 'https://photon.komoot.io/api/'
PROVIDER_ERRORS = (requests.RequestException, ValueError, TypeError, KeyError, IndexError, AttributeError)


def _get(url, params):
    response = requests.get(url, params=params, headers=HEADERS, timeout=(1.5, 3))
    response.raise_for_status()
    return response.json()


def _label(*parts):
    return ', '.join(dict.fromkeys(part for part in parts if part))


def resolve_area(area):
    """Resolve a landmark or district, falling back to city search."""
    try:
        features = _get(PHOTON, {'q': area, 'limit': 1})['features']
        if features:
            feature = features[0]
            lng, lat = feature['geometry']['coordinates'][:2]
            p = feature['properties']
            return coordinates(dict(latitude=lat, longitude=lng)), _label(p.get('name'), p.get('city'), p.get('state'), p.get('country')) or area
    except PROVIDER_ERRORS:
        pass
    data = _get('https://geocoding-api.open-meteo.com/v1/search', {'name': area, 'count': 1})
    if not data.get('results'):
        return None, None
    place = data['results'][0]
    return coordinates(place), _label(place['name'], place.get('admin1'), place.get('country'))


def published_shops(client):
    rows = []
    while True:
        page = (client.table('shop_profiles').select('id,name,slug,city,address,latitude,longitude')
                .eq('is_published', True).order('id').range(len(rows), len(rows)+499).execute().data or [])
        rows.extend(page)
        if len(page) < 500:
            return rows


def search(public_database):
    area = request.args.get('area', '').strip()
    origin = None
    label = 'All locations'
    if 'lat' in request.args or 'lng' in request.args:
        try:
            origin = coordinates(dict(latitude=request.args.get('lat'), longitude=request.args.get('lng')))
            if origin[0] is None:
                raise ValueError
            label = 'Selected location'
        except ValueError:
            return jsonify(success=False, error='Choose a valid location.'), 400
    elif not 2 <= len(area) <= 140 and (area or request.args.get('all') != '1'):
        return jsonify(success=False, error='Enter a city, neighborhood or landmark.'), 400

    try:
        client = public_database()
        rows = published_shops(client)
    except Exception:
        current_app.logger.warning('Published storefront lookup unavailable')
        return jsonify(success=False, error='The QuickRent shop directory is temporarily unavailable.'), 503

    cities = sorted({s['city'] for s in rows}, key=str.casefold)
    if not origin and area and rows:
        # Registered addresses remain searchable even when geocoding is offline.
        terms = search_key(area.replace(',', ' ')).split()
        matches = [s for s in rows if terms and all(
            term in search_key(f"{s['city']} {s['address']} {s['name']}") for term in terms)]
        if matches:
            rows, label = matches, area
        else:
            try:
                origin, label = resolve_area(area)
            except PROVIDER_ERRORS:
                return jsonify(success=False, error='Try a registered city or use your location.'), 503
            if not origin or None in origin:
                return jsonify(success=False, error='Area not found. Include a city or state.'), 404

    items = []
    for shop in rows:
        point = coordinates(shop)
        distance = distance_km(origin, point) if origin else None
        if distance is not None and distance > RADIUS_KM:
            continue
        items.append(dict(name=shop['name'], city=shop['city'], address=shop['address'],
                          lat=point[0], lng=point[1], distance_km=round(distance, 1) if origin else None,
                          url=url_for('public_shop', slug=shop['slug'])))
    items.sort(key=lambda s: (s['distance_km'] or 0, s['city'].casefold(), s['name'].casefold()))
    return jsonify(success=True, items=items, cities=cities, label=label,
                   center=dict(lat=origin[0], lng=origin[1]) if origin else None,
                   radius_km=RADIUS_KM if origin else None)
