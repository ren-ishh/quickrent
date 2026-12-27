"""Public area search. Only a published QuickRent profile supplies a storefront URL."""

from functools import lru_cache
from time import monotonic
from math import asin, cos, isfinite, radians, sin, sqrt
import os
import re
import json
from pathlib import Path
from urllib.parse import urlparse
import unicodedata

import requests
from flask import current_app, jsonify, request
from shop_profiles import attach_profile_token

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
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(min(1, h)))


def search_key(value):
    return ''.join(
        char
        for char in unicodedata.normalize('NFKD', str(value or '').casefold())
        if not unicodedata.combining(char)
    )


def _get(url, params):
    response = requests.get(url, params=params, headers=HEADERS, timeout=(1.5, 3))
    response.raise_for_status()
    return response.json()


def _label(*parts):
    return ', '.join(dict.fromkeys(part for part in parts if part))


# A street, neighborhood or a business can share the same name in multiple cities.
LAW_GATE = (31.2524109, 75.6957101)
AREA_ALIASES = {
    'lawgate': ('Law Gate, Phagwara, Punjab, India', LAW_GATE),
    'lawgateroad': ('Law Gate Road, Phagwara, Punjab, India', (31.2543666, 75.6965295)),
    'lpu': ('Lovely Professional University, Phagwara, Punjab, India', (31.2533133, 75.703277)),
}
KINDS = {'car': 'Car rental', 'bike': 'Motorbike rental', 'scooter': 'Scooter rental'}


def parse_query(text):
    """Separate rental intent from the area sent to the geocoder."""
    query = ' '.join(text.split())
    category = ''
    for kind, pattern in [
        ('scooter', r'scooters?|scooty|scooties'),
        ('bike', r'bikes?|motor\s?bikes?|motorcycles?|two[ -]wheelers?'),
        ('car', r'cars?|self[ -]drive|suvs?'),
    ]:
        if re.search(r'\b(?:' + pattern + r')\b', query, re.I):
            category = kind
            query = re.sub(r'\b(?:' + pattern + r')\b', ' ', query, flags=re.I)
            break
    query = re.sub(
        r'\b(?:top[ -]rated|best|cheap|self[ -]drive|vehicles?|rentals?|renting|rents?|hire|on rent|for rent|shops?|agencies|agency|services?|interior(?: places)?|inside|please|available|open now)\b',
        ' ',
        query,
        flags=re.I,
    )
    gps = bool(
        re.search(r'\b(?:near\s*me|around me|my location|current location|closest to me)\b', query, re.I)
    )
    query = re.sub(
        r'\b(?:near\s*me|around me|my location|current location|closest to me)\b', ' ', query, flags=re.I
    )
    query = re.sub(
        r'\b(?:nearby|nearest|close to|next to|find|show me|places near)\b', ' ', query, flags=re.I
    )
    parts = re.split(r'\b(?:in|near|around|at)\b', query, flags=re.I)
    parts = [' '.join(p.strip(' ,.-').split()) for p in parts if p.strip(' ,.-')]
    place = parts[-1] if parts else ''
    if len(parts) > 1 and name_key(parts[0]).startswith('lawgate'):
        place = parts[0]
    elif len(parts) > 1 and name_key(parts[0]) not in ('a', 'for', 'on', 'the'):
        place = ' '.join(parts)
    # Photon indexes several Indian cities under their current names.
    place = re.sub(
        r'\b(?:bangalore|banglore|bombay|madras|calcutta|cochin|gurgaon)\b',
        lambda m: {
            'bangalore': 'Bengaluru',
            'banglore': 'Bengaluru',
            'bombay': 'Mumbai',
            'madras': 'Chennai',
            'calcutta': 'Kolkata',
            'cochin': 'Kochi',
            'gurgaon': 'Gurugram',
        }[m.group().lower()],
        place,
        flags=re.I,
    )
    return place, category, gps or not place


def alias_for(query):
    folded = search_key(query)
    if re.search(r'\blaw\s*gate\b', folded):
        rest = re.sub(
            r'\b(?:law\s*gate|road|rd|lpu|lovely professional university|phagwara|maheru|jalandhar|punjab|india|144411|144402|area|market|places?|side)\b|[^\w]',
            '',
            folded,
        )
        if not rest:
            return AREA_ALIASES['lawgateroad' if re.search(r'\b(?:road|rd)\b', folded) else 'lawgate']
    if name_key(query) in ('lpu', 'lpupunjab', 'lpuphagwara', 'lovelyprofessionaluniversity'):
        return AREA_ALIASES['lpu']
    query_key = name_key(query)
    if len(query_key) >= 5:
        for row in regional_directory():
            business = name_key(row['name'])
            if business.startswith(query_key) or query_key.startswith(business):
                point = LAW_GATE if row.get('area') else (row['lat'], row['lng'])
                location = row.get('area') or row['address'].split(',')[-2].strip()
                return (row['name'] + ', ' + location, point)
    return None


def rank_areas(area, features):
    terms = set(re.findall(r'\w+', search_key(area)))
    candidates = []
    for feature in features:
        try:
            props = feature['properties']
            name = props.get('name') or props.get('street')
            if not name:
                continue
            lng, lat = feature['geometry']['coordinates'][:2]
            point = coordinates(dict(latitude=lat, longitude=lng))
            if None in point:
                continue
            label = _label(
                name, props.get('district'), props.get('city'), props.get('state'), props.get('country')
            )
            words = set(re.findall(r'\w+', search_key(label)))
            common = len(words & terms)
            exact = name_key(name) == name_key(area)
            partial = name_key(name).startswith(name_key(area))
            # A weak match for one word can put an entire search in the wrong country.
            covered = sum(t in words or (len(t) >= 3 and any(w.startswith(t) for w in words)) for t in terms)
            if not (exact or partial or covered >= max(1, len(terms) * 0.65)):
                continue
            score = (
                exact,
                common,
                partial,
                props.get('countrycode') == 'in',
                props.get('osm_key') in ('place', 'landuse', 'boundary', 'highway'),
            )
            candidates.append((score, label, point, props))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    candidates.sort(key=lambda result: result[0], reverse=True)
    unique = {}
    for _, label, point, props in candidates:
        unique.setdefault(search_key(label), (label, point, props))
    return list(unique.values())[:6]


@lru_cache(maxsize=180)
def area_choices(area, window):
    alias = alias_for(area)
    if alias:
        return [(alias[0], alias[1], {})]
    features = _get(PHOTON, {'q': area, 'limit': 10, 'lang': 'en'})['features']
    return rank_areas(area, features)


def choices(area):
    return area_choices(area, int(monotonic() // 900))


def resolve_area(area):
    try:
        candidates = choices(area)
        if candidates:
            label, point, _ = candidates[0]
            return point, label
    except PROVIDER_ERRORS:
        pass
    data = _get('https://geocoding-api.open-meteo.com/v1/search', {'name': area, 'count': 5})
    for place in data.get('results', []):
        if name_key(place['name']) == name_key(area.split(',')[0]):
            return coordinates(place), _label(place['name'], place.get('admin1'), place.get('country'))
    return None, None


def suggest(area):
    place, category, gps = parse_query(area)
    if gps or len(place) < 3:
        return jsonify(success=True, items=[])
    try:
        options = choices(place)
    except PROVIDER_ERRORS:
        options = []
    return jsonify(
        success=True, items=[dict(label=label, lat=p[0], lng=p[1], kind=category) for label, p, _ in options]
    )


OVERPASS = ('https://overpass.kumi.systems/api/interpreter', 'https://overpass-api.de/api/interpreter')
RENTAL_TYPES = {
    'car_rental': 'Car rental',
    'motorcycle_rental': 'Motorbike rental',
    'scooter_rental': 'Scooter rental',
}


def photon_shops(origin):
    data = _get(
        'https://photon.komoot.io/reverse',
        {
            'lat': origin[0],
            'lon': origin[1],
            'radius': RADIUS_KM,
            'limit': 50,
            'osm_tag': ['amenity:' + category for category in RENTAL_TYPES],
        },
    )
    shops = []
    for row in data['features']:
        props = row['properties']
        name = (props.get('name') or '').strip()
        kind = RENTAL_TYPES.get(props.get('osm_value'))
        if not name or not kind or props.get('osm_key') != 'amenity' or showroom_only(name):
            continue
        lng, lat = row['geometry']['coordinates'][:2]
        street = ' '.join(filter(None, [props.get('housenumber'), props.get('street')]))
        address = _label(street, props.get('district'), props.get('city'))
        shops.append(dict(name=name, kind=kind, address=address, lat=lat, lng=lng, source='openstreetmap'))
    return shops


def osm_shops(origin):
    """Fetch named rental businesses, including those mapped as buildings."""
    lat, lng = origin
    query = (
        f'[out:json][timeout:10];nwr["amenity"~"^(car|motorcycle|scooter)_rental$"]'
        f'["name"](around:{RADIUS_KM*1000},{lat},{lng});out center 100;'
    )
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
                if not name or not kind or tags.get('access') in ('private', 'no') or showroom_only(name):
                    continue
                point = item.get('center') or item
                city = tags.get('addr:city') or tags.get('addr:town') or tags.get('addr:village')
                street = ' '.join(filter(None, [tags.get('addr:housenumber'), tags.get('addr:street')]))
                address = tags.get('addr:full') or _label(street, tags.get('addr:suburb'), city)
                shops.append(
                    dict(
                        name=name,
                        kind=kind,
                        address=address,
                        lat=point.get('lat'),
                        lng=point.get('lon'),
                        source='openstreetmap',
                        **contacts(
                            tags.get('contact:phone') or tags.get('phone'),
                            tags.get('contact:website') or tags.get('website'),
                        ),
                    )
                )
            return shops
        except PROVIDER_ERRORS:
            continue
    raise ValueError('Map service unavailable')


def contacts(phone=None, website=None):
    info = {}
    number = re.sub(r'[\s.()\-]', '', str(phone or '').split(';')[0])
    if re.fullmatch(r'\+?\d{7,15}', number):
        info['phone'] = number
    if website and isinstance(website, str):
        try:
            target = urlparse(website)
            if target.scheme in ('http', 'https') and target.hostname and not target.username:
                info['website'] = website
        except ValueError:
            pass
    return info


VEHICLE_RENTAL_NAME = re.compile(
    r'\b(?:car|auto|vehicle|scooter|motorbike|motorcycle|bike|two[ -]wheeler)s?\s+(?:rentals?|hires?|(?:for|on) rent)\b'
    r'|\b(?:rent(?:al)?|hire)\s+(?:(?:an?|your)\s+)?(?:car|vehicle|scooter|motorbike|motorcycle|bike)s?\b'
    r'|\bself[ -]drive\b', re.I,
)
RETAIL_NAME = re.compile(r'\b(?:showrooms?|dealerships?|authori[sz]ed dealers?|sales and service|sales & service)\b', re.I)
RETAIL_TYPES = {'car_dealer', 'car_repair', 'auto_parts_store', 'bicycle_store'}


def showroom_only(name):
    return bool(RETAIL_NAME.search(name) and not VEHICLE_RENTAL_NAME.search(name))


def google_rental_kind(place, name, requested_kind):
    primary = place.get('primaryType')
    types = set(place.get('types') or ())
    named_rental = bool(VEHICLE_RENTAL_NAME.search(name))
    if primary in RETAIL_TYPES or showroom_only(name):
        return None
    if RETAIL_TYPES & types and primary != 'car_rental' and not named_rental:
        return None
    if not named_rental and 'car_rental' not in types and primary != 'car_rental':
        return None
    # Don't relabel a car dealer/rental (or any generic hit) as a bike rental
    # just because the user typed "bike". Google has no motorbike rental type.
    if named_rental and re.search(r'\b(?:scooters?|mopeds?)\b', name, re.I):
        return KINDS['scooter'] if requested_kind != 'car' else None
    if named_rental and re.search(r'\b(?:bikes?|motorbikes?|motorcycles?|two[ -]wheelers?)\b', name, re.I):
        return KINDS['bike'] if requested_kind not in ('car', 'scooter') else None
    if requested_kind in ('bike', 'scooter'):
        return None
    return KINDS['car'] if primary == 'car_rental' or 'car_rental' in types or re.search(r'\bcars?\b', name, re.I) else 'Vehicle rental'


def google_shops(origin, key, area='', kind=''):
    """Google Places Text Search handles rental intent beyond the car_rental category."""
    term = {'car': 'car rental', 'bike': 'motorbike rental', 'scooter': 'scooter rental'}.get(
        kind, 'car, motorbike and scooter rental'
    )
    query = f'{term} shops' + (f' near {area}' if area else '')
    fields = (
        'id',
        'displayName',
        'formattedAddress',
        'location',
        'businessStatus',
        'primaryType',
        'types',
        'rating',
        'userRatingCount',
        'currentOpeningHours.openNow',
        'internationalPhoneNumber',
        'websiteUri',
        'attributions',
    )
    payload = {'textQuery': query, 'pageSize': 20, 'languageCode': 'en'}
    if origin:
        payload['locationBias'] = {
            'circle': {'center': {'latitude': origin[0], 'longitude': origin[1]}, 'radius': RADIUS_KM * 1000}
        }
    response = requests.post(
        'https://places.googleapis.com/v1/places:searchText',
        headers={'X-Goog-Api-Key': key, 'X-Goog-FieldMask': ','.join('places.' + field for field in fields)},
        json=payload,
        timeout=(1.5, 4),
    )
    response.raise_for_status()
    shops = []
    for place in response.json().get('places', []):
        name = (place.get('displayName') or {}).get('text')
        point = place.get('location') or {}
        if not name or place.get('businessStatus', 'OPERATIONAL') != 'OPERATIONAL':
            continue
        rental_kind = google_rental_kind(place, name, kind)
        if not rental_kind:
            continue
        shops.append(
            dict(
                name=name,
                kind=rental_kind,
                address=place.get('formattedAddress', ''),
                lat=point.get('latitude'),
                lng=point.get('longitude'),
                source='google',
                place_id=place.get('id'),
                rating=place.get('rating'),
                review_count=place.get('userRatingCount'),
                open_now=(place.get('currentOpeningHours') or {}).get('openNow'),
                attributions=[a['provider'] for a in place.get('attributions', []) if a.get('provider')],
                **contacts(place.get('internationalPhoneNumber'), place.get('websiteUri')),
            )
        )
    return shops


@lru_cache(maxsize=1)
def regional_directory():
    try:
        path = Path(__file__).parent / 'data/phagwara-rentals.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        return [dict(row, source='overture') for row in data['shops']]
    except (OSError, ValueError, KeyError):
        current_app.logger.warning('Regional directory unavailable')
        return []


def regional_shops(origin):
    if distance_km(origin, LAW_GATE) > 2 * RADIUS_KM:
        return []
    return [
        row
        for row in regional_directory()
        if not row.get('area') or distance_km(origin, LAW_GATE) <= RADIUS_KM
    ]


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


def nearby(origin, area='', kind=''):
    key = os.getenv('GOOGLE_MAPS_API_KEY', '').strip()
    if key:
        try:
            places = google_shops(origin, key, area, kind)
            if places and (
                not origin
                or any(
                    distance_km(origin, coordinates(dict(latitude=p['lat'], longitude=p['lng']))) <= RADIUS_KM
                    for p in places
                )
            ):
                return places
        except PROVIDER_ERRORS:
            current_app.logger.warning('Google Places unavailable, checking open map listings')
    if not origin:
        return None
    try:
        return mapped_shops(origin, int(monotonic() // 600))
    except PROVIDER_ERRORS:
        return None


def name_key(name):
    return ''.join(c for c in search_key(name) if c.isalnum())


def merge_shops(registered, local, origin):
    """Never infer a booking URL or pin an address to an unverified location."""
    results, seen = [], {}
    for item in [*registered, *local]:
        key = name_key(item['name'])
        if item.get('area') and item.get('source') == 'overture':
            if key not in seen:
                results.append(dict(item, distance_km=None))
            continue
        try:
            point = coordinates(dict(latitude=item['lat'], longitude=item['lng']))
            if None in point:
                continue
        except (KeyError, ValueError):
            continue
        distance = distance_km(origin, point) if origin else None
        if distance is not None and distance > RADIUS_KM:
            continue
        duplicate = next((old for pos, old in seen.get(key, []) if distance_km(point, pos) < 0.2), None)
        if duplicate:
            for field in ('website', 'phone', 'address'):
                if not duplicate.get(field) and item.get(field):
                    duplicate[field] = item[field]
            continue
        row = dict(
            item, lat=point[0], lng=point[1], distance_km=round(distance, 3) if distance is not None else None
        )
        seen.setdefault(key, []).append((point, row))
        results.append(row)
    results.sort(key=lambda s: (s['distance_km'] is None, s['distance_km'] or 0, s['name'].casefold()))
    return results


def search(published=None):
    args = request.form if request.method == 'POST' else request.args
    area = ' '.join(args.get('area', '').split())
    if area and not 2 <= len(area) <= 140:
        return jsonify(success=False, error='Enter a city, neighborhood or landmark.'), 400
    if args.get('suggest') == '1':
        return suggest(area)
    place, inferred, gps = parse_query(area)
    kind = args.get('kind', inferred)
    if kind not in KINDS:
        kind = ''
    origin, label = None, 'All locations'
    if 'lat' in args or 'lng' in args:
        try:
            origin = coordinates(dict(latitude=args.get('lat'), longitude=args.get('lng')))
            if None in origin:
                raise ValueError
            label = args.get('label', '').strip()[:160] or 'Selected location'
        except ValueError:
            return jsonify(success=False, error='Choose a valid location.'), 400
    elif area and gps:
        return (
            jsonify(
                success=False, needs_location=True, kind=kind, error='Use your location or enter a city.'
            ),
            400,
        )
    elif not area and args.get('all') != '1':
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
        terms = search_key(place.replace(',', ' ')).split()
        matches = [
            s
            for s in registered
            if terms and all(term in search_key(f"{s['city']} {s['address']} {s['name']}") for term in terms)
        ]
        unavailable = False
        try:
            origin, label = resolve_area(place)
        except PROVIDER_ERRORS:
            unavailable = True
        if matches and (
            not origin
            or None in origin
            or all(distance_km(origin, (s['lat'], s['lng'])) > RADIUS_KM for s in matches)
        ):
            origin, label = (matches[0]['lat'], matches[0]['lng']), place
        if not origin or None in origin:
            if not os.getenv('GOOGLE_MAPS_API_KEY', '').strip():
                if unavailable:
                    return (
                        jsonify(
                            success=False, error='Area search unavailable. Use your location or move the map.'
                        ),
                        503,
                    )
                return jsonify(success=False, error='Area not found. Include a city or state.'), 404
            origin, label, registered = None, place, []

    if origin:
        origin = tuple(round(value, 4) for value in origin)
    local = nearby(origin, label if area else '', kind) if origin or area else []
    has_places = any(row.get('source') == 'google' for row in local or [])
    extra = regional_shops(origin) if origin and not has_places else []
    items = merge_shops(registered, [*(local or []), *extra], origin)
    # For a typed query, keep an explicit business or address match above nearby alternatives.
    # GPS and map searches always retain distance order.
    if area:
        match_key = name_key(label.split(',')[0])
        items.sort(
            key=lambda row: (
                0
                if match_key == name_key(row['name'])
                else 1 if row.get('area') and name_key(row['area']).startswith(match_key) else 2
            )
        )
    if local is None:
        notice = 'Some listings are unavailable. Try again or search Google Maps.'
    if notice and not items and (local is None or not origin):
        return jsonify(success=False, error=notice), 503
    return jsonify(
        success=True,
        items=[attach_profile_token(item) for item in items],
        cities=cities,
        label=label,
        notice=notice,
        kind=kind,
        remote_filters=bool((origin or area) and os.getenv('GOOGLE_MAPS_API_KEY', '').strip()),
        center=dict(lat=origin[0], lng=origin[1]) if origin else None,
        radius_km=RADIUS_KM if origin else None,
    )
