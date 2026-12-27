"""Public catalog and owner workspace. Provider state stays server-side."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from math import asin, cos, isfinite, radians, sin, sqrt
from secrets import compare_digest, token_urlsafe
from functools import wraps
import re
import unicodedata

from flask import abort, flash, redirect, render_template, request, session, url_for
from httpx import HTTPError
from postgrest.exceptions import APIError

VEHICLE_TYPES = {'car', 'bike', 'scooter'}
SHOP_FIELDS = 'id,name,slug,description,city,address,latitude,longitude,is_published,created_at'
PUBLIC_VEHICLE_FIELDS = 'id,name,type,brand,year,daily_rate,status,latitude,longitude,shop_id,description'
MISSING_MARKETPLACE = {'42P01', '42703', 'PGRST204', 'PGRST205'}


OWNER_BOOKING_FIELDS = ('id,vehicle_id,booking_ref,start_date,end_date,status,payment_status,'
                        'total_amount,pickup_location,dropoff_location')
OPEN_RENTAL_STATUSES = ('pending', 'active', 'overdue')


def owner_booking_lists(client, fleet):
    """Keep open rentals independent of the recent activity window."""
    vehicle_ids = list(fleet)
    outstanding, recent = [], []
    # Keep the PostgREST URL short even for large fleets. Each managed vehicle
    # permits at most one open rental; the historical window is capped separately.
    for index in range(0, len(vehicle_ids), 50):
        batch = vehicle_ids[index:index + 50]

        def query():
            return client.table('bookings').select(OWNER_BOOKING_FIELDS).in_('vehicle_id', batch)

        outstanding.extend(query().in_('status', OPEN_RENTAL_STATUSES)
                           .order('start_date').order('id').execute().data or [])
        recent.extend(query().order('start_date', desc=True).order('id', desc=True)
                      .limit(150).execute().data or [])

    def sort_key(row):
        return str(row.get('start_date') or ''), str(row['id'])

    recent = sorted(recent, key=sort_key, reverse=True)[:150]
    outstanding.sort(key=sort_key)
    for row in outstanding + recent:
        row['vehicle_name'] = fleet[str(row['vehicle_id'])]['name']
    return outstanding, recent


def owner_agenda(bookings, today):
    groups = {'Needs attention': [], 'Today': [], 'Next 7 days': []}

    def iso_day(value):
        try:
            return date.fromisoformat(str(value))
        except ValueError:
            return None

    def add(day, label, booking):
        if day is None or day > today + timedelta(days=7):
            return
        group = 'Needs attention' if day < today else 'Today' if day == today else 'Next 7 days'
        groups[group].append((day, label, booking))

    for booking in bookings:
        start, end = (iso_day(booking.get(key)) for key in ('start_date', 'end_date'))
        if booking['status'] == 'pending':
            add(start, 'Review pickup request', booking)
        elif booking['status'] in ('active', 'overdue'):
            if booking['status'] == 'active' and start and start >= today:
                add(start, 'Pickup', booking)
            add(end, 'Return follow-up' if end and end < today else 'Return', booking)
    for items in groups.values():
        items.sort(key=lambda item: (item[0], item[2]['vehicle_name'], item[1], str(item[2]['id'])))
    return groups


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[a-zA-Z0-9-]{1,80}', value) is not None


def text_field(values, name, limit, required=False):
    raw = values.get(name, '')
    if not isinstance(raw, str):
        raise ValueError('Enter valid text.')
    value = raw.strip()
    if len(value) > limit or (required and not value):
        label = name.replace('_', ' ').capitalize()
        raise ValueError(f'{label} is required and must be at most {limit} characters.'
                         if required else f'{label} must be at most {limit} characters.')
    return value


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


def shop_fields(values):
    lat, lng = coordinates(values)
    if lat is None:
        raise ValueError('Enter the pickup location coordinates for your public storefront.')
    name = text_field(values, 'shop_name' if 'shop_name' in values else 'name', 100, True)
    if len(name) < 2:
        raise ValueError('Enter at least two characters for the shop name.')
    return {
        'name': name,
        'description': text_field(values, 'description', 500),
        'city': text_field(values, 'city', 80, True),
        'address': text_field(values, 'address', 180, True),
        'latitude': lat, 'longitude': lng,
    }


def shop_slug(name, owner_id):
    key = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    key = re.sub(r'[^a-z0-9]+', '-', key).strip('-')[:42].rstrip('-') or 'rental-shop'
    return f'{key}-{str(owner_id).replace("-", "")[:12]}'


def vehicle_fields(values):
    kind = values.get('type')
    if kind not in VEHICLE_TYPES:
        raise ValueError('Choose car, bike, or scooter.')
    try:
        rate = Decimal(str(values.get('daily_rate', '')).strip())
        if not rate.is_finite() or not Decimal('1') <= rate <= Decimal('1000000'):
            raise InvalidOperation()
        if rate != rate.to_integral_value():
            raise InvalidOperation()
    except (InvalidOperation, ValueError):
        raise ValueError('Enter a daily rate in whole rupees between ₹1 and ₹10,00,000.') from None
    try:
        year = int(values['year']) if values.get('year') else None
        if year is not None and not 1900 <= year <= 2100:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError('Enter a valid model year, or leave it blank.') from None
    # Rented is exclusively controlled by bookings; direct edits cannot release a booked vehicle.
    status = values.get('status', 'available')
    if status not in {'available', 'maintenance', 'rented'}:
        raise ValueError('Choose an available or maintenance status.')
    lat, lng = coordinates(values)
    return {
        'name': text_field(values, 'name', 100, True), 'type': kind,
        'brand': text_field(values, 'brand', 70), 'year': year, 'fuel': text_field(values, 'fuel', 30) or 'Petrol',
        'daily_rate': int(rate), 'latitude': lat, 'longitude': lng,
        'description': text_field(values, 'description', 500), 'status': status,
    }


def distance_km(a, b):
    lat1, lng1, lat2, lng2 = map(radians, (*a, *b))
    h = sin((lat2-lat1)/2)**2 + cos(lat1)*cos(lat2)*sin((lng2-lng1)/2)**2
    return 6371 * 2 * asin(sqrt(min(1, h)))


def published_shops(client):
    # The public projection omits owner identities and unpublished storefronts.
    shops = []
    while True:
        page = (client.table('marketplace_shops').select('id,name,slug,city,address,latitude,longitude')
                .eq('is_published', True).order('id').range(len(shops), len(shops) + 499).execute().data or [])
        for shop in page:
            shops.append(dict(name=shop['name'], city=shop['city'], address=shop['address'],
                              lat=shop['latitude'], lng=shop['longitude'], source='quickrent',
                              url=url_for('public_shop', slug=shop['slug'])))
        if len(page) < 500:
            return shops


def first(query):
    rows = query.limit(1).execute().data or []
    return rows[0] if rows else None


def try_owner_shop(client, owner_id):
    return first(client.table('shop_profiles').select(SHOP_FIELDS).eq('owner_id', owner_id))


def complete_owner_setup(client, user):
    """Called only after the provider authenticates the user. RLS binds the write to auth.uid()."""
    current = try_owner_shop(client, user.id)
    if current:
        return current
    metadata = getattr(user, 'user_metadata', None) or {}
    pending = metadata.get('quickrent_storefront')
    if not isinstance(pending, dict):
        return None
    fields = shop_fields(pending)
    new = dict(fields, owner_id=user.id, slug=shop_slug(fields['name'], user.id), is_published=False)
    try:
        inserted = client.table('shop_profiles').insert(new).execute().data
        if inserted:
            return inserted[0]
    except APIError as exc:
        if exc.code != '23505':
            raise
    return try_owner_shop(client, user.id)


def decorate_ratings(db, shops, vehicles):
    if not shops:
        return
    ids = [shop['id'] for shop in shops]
    shop_ratings = db.table('marketplace_shop_ratings').select('shop_id,rating_avg,rating_count').in_(
        'shop_id', ids).execute().data or []
    vehicle_ratings = []
    if vehicles:
        vehicle_ratings = db.table('marketplace_vehicle_ratings').select(
            'vehicle_id,rating_avg,rating_count').in_('vehicle_id', [row['id'] for row in vehicles]).execute().data or []
    for rows, ratings, key in ((shops, shop_ratings, 'shop_id'), (vehicles, vehicle_ratings, 'vehicle_id')):
        by_id = {str(r[key]): r for r in ratings}
        for row in rows:
            summary = by_id.get(str(row['id']), {})
            row['rating_avg'] = summary.get('rating_avg')
            row['rating_count'] = summary.get('rating_count', 0)


DISCOVERY_SORTS = {
    'nearby': 'Nearest first (when location is set)',
    'price_low': 'Price: low to high',
    'price_high': 'Price: high to low',
    'rating': 'Highest verified rating',
}

def search_key(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', str(value or '').casefold())
                   if not unicodedata.combining(char))

def budget_filter(raw):
    if not raw or len(raw) > 12:
        return None
    try:
        amount = Decimal(raw)
        if amount.is_finite() and Decimal('1') <= amount <= Decimal('1000000'):
            return amount.quantize(Decimal('0.01'), rounding=ROUND_DOWN)
    except InvalidOperation:
        pass
    return None

def order_catalog(vehicles, mode):
    def name(row):
        return search_key(row['name']), str(row['id'])

    if mode == 'price_low':
        vehicles.sort(key=lambda row: (float(row['daily_rate']), *name(row)))
    elif mode == 'price_high':
        vehicles.sort(key=lambda row: (-float(row['daily_rate']), *name(row)))
    elif mode == 'rating':
        vehicles.sort(key=lambda row: (row['rating_avg'] is None, -float(row['rating_avg'] or 0),
                                       -row['rating_count'], *name(row)))
    else:
        vehicles.sort(key=lambda row: (row['distance_km'] is None,
                                       row['distance_km'] if row['distance_km'] is not None else 0, *name(row)))


def register_marketplace(app, public_database, user_database, new_supabase, provision_owner):
    def mk_token():
        return session.setdefault('marketplace_form_token', token_urlsafe(24))

    def posted():
        token = request.form.get('form_token', '')
        if not compare_digest(mk_token().encode(), token.encode()):
            abort(400, 'Please reload the form and try again.')
        return request.form

    def render(name, **ctx):
        if name in ('home', 'shop', 'vehicle'):
            return render_template(f'marketplace/{name}.html', **ctx)
        return render_template(f'marketplace/{name}.html', csrf_token=mk_token(), form_token=mk_token(), **ctx)

    def unavailable(name, **ctx):
        app.logger.exception('QuickRent marketplace operation could not complete')
        return render(name, error='This part of QuickRent is temporarily unavailable. Please try again.', **ctx), 503

    def load_owner(f):
        @wraps(f)
        def guarded(*args, **kwargs):
            if not app.config['MARKETPLACE_ENABLED']:
                return render('home', shops=[], vehicles=[], marketplace_disabled=True, notice='The public marketplace is not enabled in this environment.'), 503
            if not session.get('shop_owner') or not session.get('access_token'):
                if request.method != 'GET':
                    abort(401)
                return redirect(url_for('shop_sign_in'))
            try:
                client = user_database()
                shop = try_owner_shop(client, session['shop_owner']['user_id'])
            except Exception:
                return unavailable('dashboard', shop=None, vehicles=[], bookings=[])
            return f(client, shop, *args, **kwargs)
        return guarded

    @app.get('/browse')
    def marketplace():
        kind = request.args.get('type', 'all')
        kind = kind if kind in VEHICLE_TYPES else 'all'
        city = request.args.get('city', '').strip()[:80]
        keyword = request.args.get('q', '').strip()[:80]
        terms = search_key(keyword).split()
        budget = budget_filter(request.args.get('max_rate', '').strip())
        sort = request.args.get('sort', 'nearby')
        if sort not in DISCOVERY_SORTS:
            sort = 'nearby'
        location = None
        try:
            location = coordinates({'latitude': request.args.get('lat'), 'longitude': request.args.get('lng')})
            if location == (None, None):
                location = None
            else:
                # Browse URLs only retain approximate location; pickup data uses the booking flow.
                location = tuple(round(point, 2) for point in location)
        except ValueError:
            # A malformed search coordinate should not erase the catalog.
            pass
        ctx = {'kind': kind, 'type_filter': kind, 'city': city, 'lat': location[0] if location else None,
               'lng': location[1] if location else None, 'keyword': keyword,
               'budget': format(budget.normalize(), 'f') if budget is not None else '',
               'sort': sort, 'sorts': DISCOVERY_SORTS}
        if not app.config['MARKETPLACE_ENABLED']:
            return render('home', shops=[], vehicles=[], marketplace_disabled=True,
                          notice='The public marketplace is not enabled here yet. Existing riders can still sign in.', **ctx)
        try:
            db = public_database()
            shops = db.table('marketplace_shops').select(SHOP_FIELDS).eq('is_published', True).order('name').limit(150).execute().data or []
            if city:
                shops = [shop for shop in shops if search_key(city) in search_key(shop['city'])]
            by_id = {str(shop['id']): shop for shop in shops}
            vehicles = []
            if by_id:
                q = db.table('marketplace_vehicles').select(PUBLIC_VEHICLE_FIELDS).eq('status', 'available').in_('shop_id', list(by_id))
                if kind != 'all':
                    q = q.eq('type', kind)
                if budget is not None:
                    # Supabase stores daily_rate as an integer. Floor fractional
                    # limits without admitting prices above the chosen maximum.
                    q = q.lte('daily_rate', int(budget))
                if sort in ('price_low', 'price_high'):
                    q = q.order('daily_rate', desc=sort == 'price_high')
                vehicles = q.order('name').limit(250).execute().data or []
            if terms:
                def matching_vehicle(row):
                    shop = by_id[str(row['shop_id'])]
                    fields = [row.get('name'), row.get('brand'), row.get('type'), shop.get('name'), shop.get('city')]
                    haystack = ' '.join(search_key(field) for field in fields)
                    return all(term in haystack for term in terms)
                vehicles = [row for row in vehicles if matching_vehicle(row)]
                shown_shop_ids = {str(row['shop_id']) for row in vehicles}
                shops = [shop for shop in shops if str(shop['id']) in shown_shop_ids
                         or all(term in search_key(f"{shop['name']} {shop['city']}") for term in terms)]
            decorate_ratings(db, shops, vehicles)
            for vehicle in vehicles:
                shop = by_id[str(vehicle['shop_id'])]
                vehicle['shop'] = shop
                vehicle['distance_km'] = None
                if location:
                    lat, lng = vehicle.get('latitude'), vehicle.get('longitude')
                    if lat is None or lng is None:
                        lat, lng = shop.get('latitude'), shop.get('longitude')
                    if lat is not None and lng is not None:
                        vehicle['distance_km'] = round(distance_km(location, (float(lat), float(lng))), 1)
            order_catalog(vehicles, sort)
            return render('home', shops=shops, vehicles=vehicles, **ctx)
        except APIError as exc:
            if exc.code in MISSING_MARKETPLACE:
                return render('home', shops=[], vehicles=[], notice='The public marketplace is not enabled yet. Existing riders can still sign in.', **ctx)
            return unavailable('home', shops=[], vehicles=[], **ctx)
        except Exception:
            return unavailable('home', shops=[], vehicles=[], **ctx)

    @app.get('/shops/<slug>')
    def public_shop(slug):
        if not app.config['MARKETPLACE_ENABLED'] or not identifier(slug):
            abort(404)
        try:
            db = public_database()
            shop = first(db.table('marketplace_shops').select(SHOP_FIELDS).eq('slug', slug).eq('is_published', True))
            if not shop:
                abort(404)
            vehicles = db.table('marketplace_vehicles').select(PUBLIC_VEHICLE_FIELDS).eq('shop_id', shop['id']).order('name').limit(150).execute().data or []
            reviews = db.table('verified_rental_reviews').select('vehicle_id,shop_id,rating,comment,verified_at').eq(
                'shop_id', shop['id']).order('verified_at', desc=True).limit(150).execute().data or []
            decorate_ratings(db, [shop], vehicles)
            names = {str(vehicle['id']): vehicle['name'] for vehicle in vehicles}
            for review in reviews:
                review['vehicle_name'] = names.get(str(review['vehicle_id']))
                review['created_at'] = review['verified_at']
            return render('shop', shop=shop, vehicles=vehicles, reviews=reviews)
        except (APIError, HTTPError):
            app.logger.exception('Could not load public storefront')
            return render_template('marketplace/listing_unavailable.html', kind='shop'), 503

    @app.get('/vehicle/<vehicle_id>')
    def public_vehicle(vehicle_id):
        if not app.config['MARKETPLACE_ENABLED'] or not identifier(vehicle_id):
            abort(404)
        try:
            db = public_database()
            vehicle = first(db.table('marketplace_vehicles').select(PUBLIC_VEHICLE_FIELDS).eq('id', vehicle_id))
            if not vehicle:
                abort(404)
            shop = first(db.table('marketplace_shops').select(SHOP_FIELDS).eq('id', vehicle['shop_id']).eq('is_published', True))
            if not shop:
                abort(404)
            decorate_ratings(db, [shop], [vehicle])
            reviews = db.table('verified_rental_reviews').select('rating,comment,verified_at').eq(
                'vehicle_id', vehicle_id).order('verified_at', desc=True).limit(100).execute().data or []
            return render('vehicle', vehicle=vehicle, shop=shop, reviews=reviews)
        except (APIError, HTTPError):
            app.logger.exception('Could not load public vehicle listing')
            return render_template('marketplace/listing_unavailable.html', kind='vehicle'), 503

    @app.route('/shop/register', methods=['GET', 'POST'])
    def shop_register():
        if not app.config['MARKETPLACE_ENABLED']:
            return render('register', values={}, error='Storefront registration is not enabled in this environment.',
                          marketplace_disabled=True), 503
        if session.get('shop_owner'):
            return redirect(url_for('shop_dashboard'))
        values = {}
        if request.method == 'POST':
            form = posted()
            values = {key: form.get(key, '') for key in
                      ('name','email','shop_name','city','address','description','latitude','longitude')}
            try:
                fields = shop_fields(values)
                email = text_field(values, 'email', 254, True)
                owner_name = text_field(values, 'name', 100, True)
                if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
                    raise ValueError('Enter a valid email address.')
                password = form.get('password', '')
                if len(password) < 8 or password != form.get('confirm'):
                    raise ValueError('Use at least 8 characters and enter the same password twice.')
                provider = new_supabase()
                signup = provider.auth.sign_up({'email': email, 'password': password,
                                       'options': {'data': {'quickrent_storefront': fields, 'full_name': owner_name}}})
                # A duplicate signup can return an obfuscated user with no identities.
                # Storefront metadata supplies defaults only, never the account role.
                if signup.user and signup.user.identities:
                    provision_owner(signup.user.id)
                # Do not disclose whether an email was already registered.
                flash('Check your inbox for a confirmation link, then sign in to finish setting up your shop.', 'success')
                return redirect(url_for('login'))
            except ValueError as exc:
                return render('register', values=values, error=str(exc)), 400
            except Exception:
                return unavailable('register', values=values)
        return render('register', values=values)

    def owner_workspace(client, shop, *, editor=None, vehicle=None, values=None, error=None):
        try:
            vehicles = client.table('vehicles').select('*').eq('shop_id', shop['id']).order('name').execute().data or []
            fleet = {str(row['id']): row for row in vehicles}
            outstanding, bookings = owner_booking_lists(client, fleet)
            today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        except Exception:
            return unavailable('dashboard', shop=None, vehicles=[], bookings=[])

        if editor == 'edit' and vehicle is None:
            vehicle = fleet.get(request.args.get('edit', ''))
            if vehicle is None:
                abort(404)

        try:
            reviews = client.table('shop_verified_reviews').select(
                'vehicle_id,rating,comment,verified_at'
            ).eq('shop_id', shop['id']).order('verified_at', desc=True).limit(5).execute().data or []
        except (APIError, HTTPError):
            app.logger.warning('Shop workspace reviews could not be loaded')
            reviews = None

        payments = [b for b in bookings if b.get('payment_status') in ('paid', 'pending', 'failed', 'refunded')]
        paid_value = Decimal('0')
        for row in payments:
            if row.get('payment_status') == 'paid':
                try:
                    amount = Decimal(str(row.get('total_amount')))
                    if amount.is_finite() and amount >= 0:
                        paid_value += amount
                except InvalidOperation:
                    pass

        return render('dashboard', shop=shop, vehicles=vehicles, active=outstanding,
                      history=[b for b in bookings if b.get('status') not in OPEN_RENTAL_STATUSES],
                      agenda=owner_agenda(outstanding, today), agenda_date=today,
                      payments=payments, paid_value=paid_value, reviews=reviews, fleet=fleet,
                      editor=editor, edit_vehicle=vehicle, editor_values=values, error=error), 400 if error else 200

    @app.get('/shop/sign-in')
    def shop_sign_in():
        if session.get('shop_owner') and session.get('access_token'):
            return redirect(url_for('shop_dashboard'))
        session['shop_entry'] = True
        return redirect(url_for('login'))

    @load_owner
    def authenticated_shop_dashboard(client, shop):
        if not shop:
            return redirect(url_for('shop_settings'))
        editor = 'edit' if 'edit' in request.args else None
        return owner_workspace(client, shop, editor=editor)

    @app.get('/shop/dashboard')
    def shop_dashboard():
        if not session.get('shop_owner') or not session.get('access_token'):
            # Preview the layout only. No owner data, provider call, or write form.
            return render_template('marketplace/owner_preview.html', preview=True)
        return authenticated_shop_dashboard()

    @app.route('/shop/settings', methods=['GET','POST'])
    @load_owner
    def shop_settings(client, shop):
        values = dict(shop or {})
        if request.method == 'POST':
            form = posted()
            values = dict(form)
            try:
                data = shop_fields(values)
                data['is_published'] = form.get('is_published') in {'on','1','true'}
                if shop:
                    saved = client.table('shop_profiles').update(data).eq('id', shop['id']).eq(
                        'owner_id', session['shop_owner']['user_id']).execute()
                else:
                    owner = session['shop_owner']['user_id']
                    saved = client.table('shop_profiles').insert(
                        dict(data, owner_id=owner, slug=shop_slug(data['name'], owner))).execute()
                if not saved.data:
                    raise ValueError('We could not confirm the storefront was saved. Reload before trying again.')
                flash('Storefront saved.', 'success')
                return redirect(url_for('shop_dashboard', _anchor='storefront'))
            except ValueError as exc:
                if shop and form.get('workspace') == '1':
                    return owner_workspace(client, shop, editor='storefront', values=values, error=str(exc))
                return render('settings', shop=shop, values=values, error=str(exc)), 400
            except Exception:
                return unavailable('settings', shop=shop, values=values)
        return render('settings', shop=shop, values=values)

    def edit_vehicle(client, shop, existing=None):
        values = dict(existing or {})
        if request.method == 'POST':
            form = posted()
            values = dict(form)
            try:
                data = vehicle_fields(values)
                if existing and existing.get('status') == 'rented':
                    # Prevent rate or status edits from changing the terms of an active allocation.
                    if data['status'] != 'rented' or float(existing.get('daily_rate')) != data['daily_rate']:
                        raise ValueError('Keep the rate and rental status unchanged until the booking ends.')
                elif data['status'] == 'rented':
                    raise ValueError('Rental status is determined by incoming bookings.')
                if existing:
                    saved = client.table('vehicles').update(data).eq('id', existing['id']).eq('shop_id', shop['id']).execute()
                else:
                    saved = client.table('vehicles').insert(dict(data, shop_id=shop['id'])).execute()
                if not saved.data:
                    raise ValueError('We could not confirm the vehicle was saved. Reload before trying again.')
                flash('Vehicle listing saved.', 'success')
                return redirect(url_for('shop_dashboard', _anchor='fleet'))
            except ValueError as exc:
                if form.get('workspace') == '1':
                    return owner_workspace(client, shop, editor='edit' if existing else 'new',
                                           vehicle=existing, values=values, error=str(exc))
                return render('vehicle_form', shop=shop, vehicle=existing, values=values, error=str(exc)), 400
            except Exception:
                return unavailable('vehicle_form', shop=shop, vehicle=existing, values=values)
        return render('vehicle_form', shop=shop, vehicle=existing, values=values)

    @app.route('/shop/vehicles/new', methods=['GET','POST'])
    @load_owner
    def shop_vehicle_new(client, shop):
        return edit_vehicle(client, shop) if shop else redirect(url_for('shop_settings'))

    @app.route('/shop/vehicles/<vehicle_id>/edit', methods=['GET','POST'])
    @load_owner
    def shop_vehicle_edit(client, shop, vehicle_id):
        if not shop or not identifier(vehicle_id):
            abort(404)
        existing = first(client.table('vehicles').select('*').eq('id', vehicle_id).eq('shop_id', shop['id']))
        if not existing:
            abort(404)
        return edit_vehicle(client, shop, existing)

    @app.post('/shop/bookings/<booking_id>/status')
    @load_owner
    def shop_booking_status(client, shop, booking_id):
        form = posted()
        if not shop or not identifier(booking_id):
            abort(404)
        state = {'accept':'active', 'decline':'cancelled', 'complete':'completed'}.get(form.get('action'))
        if not state:
            abort(400)
        try:
            outcome = client.rpc('shop_set_booking_status',
                                 {'booking_id': booking_id, 'requested_status': state}).execute().data
            if outcome is True:
                flash('Booking status updated.', 'success')
            elif outcome is False:
                flash('This booking is no longer available for that change.', 'error')
            else:
                flash('Could not confirm the change. Check the booking before trying again.', 'error')
        except (APIError, HTTPError):
            flash('Could not confirm the change. Check the booking before trying again.', 'error')
        return redirect(url_for('shop_dashboard'))

    @app.post('/shop/logout')
    def shop_logout():
        posted()
        session.clear()
        return redirect(url_for('marketplace'))

    from comparison import register_comparison
    register_comparison(app, public_database)
