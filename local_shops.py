"""Public area search. Only a published QuickRent profile supplies a storefront URL."""
from functools import lru_cache
from time import monotonic
from math import asin, cos, isfinite, radians, sin, sqrt
import os
import unicodedata

import requests
from flask import current_app, jsonify, request

RADIUS_KM = 20
HEADERS = {'User-Agent': 'QuickRent/1.0 (https://quickrent.vercel.app/)'}
PHOTON = 'https://photon.komoot.io/api/'
PROVIDER_ERRORS = (requests.RequestException, ValueError, TypeError, KeyError, IndexError, AttributeError)


def coordinates(values):
    raw_lat, raw_lng = values.get('latitude'), values.get('longitude')
    if raw_lat in (None, '') and raw_lng in (None, ''):
        return None, None
    try:
        lat, lng = float(raw_lat), float(raw_lng)
    except (TypeError, ValueError):
        raise ValueError('Enter both latitude and longitude, or leave both blank.') from None
    if not (isfinite(lat) and isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError('Enter a latitude from −90 to 90 and longitude from −180 to 180.')
    return lat, lng


def distance_km(a, b):
    lat1, lng1, lat2, lng2 = map(radians, (*a, *b))
    h = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lng2-lng1)/2)**2
    return 6371 * 2 * asin(sqrt(min(1, h)))


def search_key(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', str(value or '').casefold())
                   if not unicodedata.combining(char))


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


OVERPASS = ('https://overpass.kumi.systems/api/interpreter', 'https://overpass-api.de/api/interpreter')
RENTAL_TYPES = {'car_rental': 'Car rental', 'motorcycle_rental': 'Motorbike rental',
                'scooter_rental': 'Scooter rental'}


def photon_shops(origin):
    data = _get('https://photon.komoot.io/reverse', {
        'lat': origin[0], 'lon': origin[1], 'radius': RADIUS_KM, 'limit': 50,
        'osm_tag': ['amenity:' + category for category in RENTAL_TYPES],
    })
    shops = []
    for row in data['features']:
        props = row['properties']
        name = (props.get('name') or '').strip()
        kind = RENTAL_TYPES.get(props.get('osm_value'))
        if not name or not kind or props.get('osm_key') != 'amenity':
            continue
        lng, lat = row['geometry']['coordinates'][:2]
        street = ' '.join(filter(None, [props.get('housenumber'), props.get('street')]))
        address = _label(street, props.get('district'), props.get('city'))
        shops.append(dict(name=name, kind=kind, address=address, lat=lat, lng=lng, source='openstreetmap'))
    return shops


def osm_shops(origin):
    """Fetch named rental businesses, including those mapped as buildings."""
    lat, lng = origin
    query = (f'[out:json][timeout:10];nwr["amenity"~"^(car|motorcycle|scooter)_rental$"]'
             f'["name"](around:{RADIUS_KM*1000},{lat},{lng});out center 100;')
    for endpoint in OVERPASS:
        try:
            response = requests.get(endpoint, params={'data': query}, headers=HEADERS, timeout=(1.5, 4))
            response.raise_for_status()
            data = response.json()
            if data.get('remark') or not isinstance(data.get('elements'), list):
                continue
            shops = []
            for item in data['elements']:
                tags = item.get('tags') or {}
                kind = RENTAL_TYPES.get(tags.get('amenity'))
                name = (tags.get('name') or '').strip()
                if not name or not kind or tags.get('access') in ('private', 'no'):
                    continue
                point = item.get('center') or item
                city = tags.get('addr:city') or tags.get('addr:town') or tags.get('addr:village')
                street = ' '.join(filter(None, [tags.get('addr:housenumber'), tags.get('addr:street')]))
                address = tags.get('addr:full') or _label(street, tags.get('addr:suburb'), city)
                shops.append(dict(name=name, kind=kind, address=address, lat=point.get('lat'),
                                  lng=point.get('lon'), source='openstreetmap'))
            return shops
        except PROVIDER_ERRORS:
            continue
    raise ValueError('Map service unavailable')


def google_shops(origin, key):
    """Optional fallback. Google results are displayed as a separate list without Leaflet pins."""
    response = requests.post('https://places.googleapis.com/v1/places:searchNearby',
        headers={'X-Goog-Api-Key': key,
                 'X-Goog-FieldMask': 'places.id,places.displayName,places.formattedAddress,places.location,places.businessStatus'},
        json={'includedTypes': ['car_rental'], 'maxResultCount': 20, 'rankPreference': 'DISTANCE',
              'locationRestriction': {'circle': {'center': {'latitude': origin[0], 'longitude': origin[1]},
                                                 'radius': RADIUS_KM*1000}}},
        timeout=(1.5, 4))
    response.raise_for_status()
    shops = []
    for place in response.json().get('places', []):
        name = (place.get('displayName') or {}).get('text')
        point = place.get('location') or {}
        if name and place.get('businessStatus', 'OPERATIONAL') == 'OPERATIONAL':
            shops.append(dict(name=name, kind='Car rental', address=place.get('formattedAddress', ''),
                              lat=point.get('latitude'), lng=point.get('longitude'),
                              source='google', place_id=place.get('id')))
    return shops


@lru_cache(maxsize=100)
def mapped_shops(origin, window):
    # Reuse public OSM results for the same rounded search center for up to ten minutes.
    found_empty = False
    for provider in (photon_shops, osm_shops):
        try:
            rows = provider(origin)
            if rows:
                return rows
            found_empty = True
        except PROVIDER_ERRORS:
            continue
    if not found_empty:
        raise ValueError('No local directory available')
    return []


def nearby(origin):
    try:
        rows = mapped_shops(origin, int(monotonic() // 600))
    except PROVIDER_ERRORS:
        rows = None
    key = os.getenv('GOOGLE_MAPS_API_KEY', '').strip()
    if not rows and key:
        try:
            rows = google_shops(origin, key)
        except PROVIDER_ERRORS:
            pass
    return rows


def name_key(name):
    return ''.join(c for c in search_key(name) if c.isalnum())


def merge_shops(registered, local, origin):
    """Keep distinct branches. Prefer the verified booking link when the same shop is mapped twice."""
    results = []
    seen = {}
    for item in [*registered, *local]:
        try:
            point = coordinates(dict(latitude=item['lat'], longitude=item['lng']))
            if None in point:
                continue
        except (KeyError, ValueError):
            continue
        distance = distance_km(origin, point) if origin else None
        if distance is not None and distance > RADIUS_KM:
            continue
        key = name_key(item['name'])
        if key and any(distance_km(point, other) < .15 for other in seen.get(key, [])):
            continue
        seen.setdefault(key, []).append(point)
        results.append(dict(item, lat=point[0], lng=point[1],
                            distance_km=round(distance, 1) if distance is not None else None))
    results.sort(key=lambda s: (s['distance_km'] or 0, s['name'].casefold()))
    return results


def search(published=None):
    area = request.args.get('area', '').strip()
    origin, label = None, 'All locations'
    if 'lat' in request.args or 'lng' in request.args:
        try:
            origin = coordinates(dict(latitude=request.args.get('lat'), longitude=request.args.get('lng')))
            if None in origin:
                raise ValueError
            label = 'Selected location'
        except ValueError:
            return jsonify(success=False, error='Choose a valid location.'), 400
    elif not 2 <= len(area) <= 140 and (area or request.args.get('all') != '1'):
        return jsonify(success=False, error='Enter a city, neighborhood or landmark.'), 400

    registered, notice = [], ''
    if published:
        try:
            registered = published()
        except Exception:
            current_app.logger.warning('QuickRent directory unavailable')
            notice = 'QuickRent listings are temporarily unavailable.'
    cities = sorted({s['city'] for s in registered}, key=str.casefold)
    if not origin and area:
        terms = search_key(area.replace(',', ' ')).split()
        matches = [s for s in registered if terms and all(
            term in search_key(f"{s['city']} {s['address']} {s['name']}") for term in terms)]
        try:
            origin, label = resolve_area(area)
        except PROVIDER_ERRORS:
            if not matches:
                return jsonify(success=False, error='Area search unavailable. Use your location or move the map.'), 503
        if matches and (not origin or None in origin or all(
                distance_km(origin, (s['lat'], s['lng'])) > RADIUS_KM for s in matches)):
            origin, label = (matches[0]['lat'], matches[0]['lng']), area
        if not origin or None in origin:
            return jsonify(success=False, error='Area not found. Include a city or state.'), 404

    if origin:
        origin = tuple(round(value, 3) for value in origin)
    local = nearby(origin) if origin else []
    items = merge_shops(registered, local or [], origin)
    if local is None:
        notice = 'Local listings are temporarily unavailable. Try again or search Google Maps.'
    if notice and not items and (local is None or not origin):
        return jsonify(success=False, error=notice), 503
    return jsonify(success=True, items=items, cities=cities, label=label, notice=notice,
                   center=dict(lat=origin[0], lng=origin[1]) if origin else None,
                   radius_km=RADIUS_KM if origin else None)
