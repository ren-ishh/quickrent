from flask import Flask, render_template, jsonify, request, redirect, url_for, session, flash, g
from supabase import create_client
from supabase.lib.client_options import SyncClientOptions
from supabase_auth.errors import AuthApiError
from werkzeug.local import LocalProxy
from postgrest.exceptions import APIError
from marketplace import complete_owner_setup, identifier, register_marketplace, published_shops
from secrets import compare_digest, token_urlsafe
from time import time
from urllib.parse import urlsplit
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from config import SUPABASE_URL, SUPABASE_KEY, SUPABASE_SERVICE_ROLE_KEY, FLASK_SECRET_KEY, PRODUCTION, MARKETPLACE_ENABLED, SENDGRID_API_KEY, SENDGRID_FROM_EMAIL
from functools import wraps
import os, random, string
import local_shops
from shop_profiles import register_shop_profile_route
from release_checks import production_ready
from datetime import date, datetime, timezone
from uuid import NAMESPACE_URL, uuid5
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = FLASK_SECRET_KEY

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=PRODUCTION,
    MARKETPLACE_ENABLED=MARKETPLACE_ENABLED,
)

def new_supabase(key=None):
    return create_client(SUPABASE_URL, key or SUPABASE_KEY, options=SyncClientOptions(
        auto_refresh_token=False, persist_session=False, postgrest_client_timeout=15,
    ))

def request_database():
    if 'quickrent_db' not in g:
        client = new_supabase(SUPABASE_SERVICE_ROLE_KEY)
        token = session.get('access_token')
        if token and not SUPABASE_SERVICE_ROLE_KEY:
            client.postgrest.auth(token)
        g.quickrent_db = client
    return g.quickrent_db

db = LocalProxy(request_database)

def user_database():
    if 'quickrent_user_db' not in g:
        token = session.get('access_token')
        if not token:
            raise PermissionError('Sign in again to continue.')
        client = new_supabase()
        client.postgrest.auth(token)
        g.quickrent_user_db = client
    return g.quickrent_user_db

def public_database():
    # Public browsing always uses the anonymous projection, even when a server key exists.
    return new_supabase()

@app.get('/health')
def health():
    ready = os.getenv('VERCEL_ENV') == 'production' and production_ready()
    return jsonify(ready=ready, commit=os.getenv('VERCEL_GIT_COMMIT_SHA'),
                   workspace=app.config['MARKETPLACE_ENABLED']), 200 if ready else 503, {'Cache-Control':'no-store'}


@app.get('/sw.js')
def service_worker():
    response = app.send_static_file('pwa/sw.js')
    response.headers['Cache-Control'] = 'no-cache'
    response.headers['Service-Worker-Allowed'] = '/'
    return response

@app.after_request
def marketplace_privacy(response):
    private_path = request.path.startswith(('/shop/', '/customer/', '/api/', '/login', '/dashboard'))
    signed_in_html = response.mimetype == 'text/html' and any(
        key in session for key in ('user', 'customer', 'shop_owner'))
    if private_path or signed_in_html:
        response.headers['Cache-Control'] = 'no-store'
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Content-Security-Policy', "frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
    response.headers.setdefault('Referrer-Policy', 'same-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(self)')
    return response

@app.before_request
def protect_browser_writes():
    # See the endpoint-specific form tokens as the primary check for login and
    # storefront forms; this additionally rejects cross-origin browser writes.
    if request.method in ('GET', 'HEAD', 'OPTIONS') and request.endpoint not in ('logout', 'customer_logout'):
        return
    site = request.headers.get('Sec-Fetch-Site')
    origin = request.headers.get('Origin')
    referrer = request.headers.get('Referer')
    expected = ('https' if PRODUCTION else request.scheme, request.host.lower())
    blocked = site in ('cross-site', 'same-site')
    if not blocked and (origin or (not site and referrer)):
        if origin == 'null' and site == 'same-origin':
            return  # a same-origin form can deliberately suppress its referrer
        try:
            source = urlsplit(origin or referrer)
            blocked = (source.scheme, source.netloc.lower()) != expected
        except ValueError:
            blocked = True
    if blocked:
        if request.path.startswith('/api/'):
            return jsonify(success=False, error='Open QuickRent directly and try again.'), 403
        return 'Open QuickRent directly and try again.', 403

def provision_shop_owner(user_id):
    # Only called for a new Auth signup. An existing profile must never change role.
    if not SUPABASE_SERVICE_ROLE_KEY:
        raise RuntimeError('Shop registration needs the server-side data client.')
    db.table('profiles').insert({'id': user_id, 'role': 'owner'}).execute()


register_marketplace(app, lambda: public_database(), lambda: user_database(), lambda: new_supabase(),
                     lambda user_id: provision_shop_owner(user_id))
register_shop_profile_route(app)

@app.before_request
def expire_login():
    expires = session.get('auth_expires')
    if any(key in session for key in ('user', 'customer', 'shop_owner')) and (not isinstance(expires, (int, float)) or expires <= time()):
        session.clear()
        g.login_expired = True

def require_sign_in(endpoint):
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'error': 'Sign in again to continue.'}), 401
    if request.method == 'GET':
        if getattr(g, 'login_expired', False):
            session['login_expired_notice'] = True
        if endpoint == 'customer_login':
            session.pop('rider_destination', None)
            view = request.endpoint
            if view == 'customer_vehicles':
                vehicle_id = request.args.get('vehicle_id')
                if identifier(vehicle_id):
                    session['rider_destination'] = [view, vehicle_id]
            elif view in ('customer_booking_detail', 'customer_booking_calendar'):
                booking_id = (request.view_args or {}).get('booking_id')
                if identifier(booking_id):
                    session['rider_destination'] = ['customer_booking_detail', booking_id]
            elif view == 'customer_bookings':
                session['rider_destination'] = [view, None]
    return redirect(url_for(endpoint))

def rider_destination(saved):
    # Destinations are fixed local GET routes. Each view still checks booking ownership.
    if not isinstance(saved, list) or len(saved) != 2:
        return None
    view, item_id = saved
    if view == 'customer_bookings':
        return url_for('customer_bookings')
    if identifier(item_id):
        if view == 'customer_vehicles':
            return url_for('customer_vehicles', vehicle_id=item_id)
        if view == 'customer_booking_detail':
            return url_for('customer_booking_detail', booking_id=item_id)
    return None

# ══════════════════════════════════════
# GLOBAL VARIABLES FOR ALL HTML TEMPLATES
# ══════════════════════════════════════
@app.context_processor
def inject_globals():
    return {
        'user': session.get('user'),
        'customer': session.get('customer'),
        'shop_owner': session.get('shop_owner')
    }

# ══════════════════════════════════════
# AUTH DECORATORS
# ══════════════════════════════════════
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            return require_sign_in('login')
        return f(*args, **kwargs)
    return decorated

def customer_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'customer' not in session:
            return require_sign_in('customer_login')
        return f(*args, **kwargs)
    return decorated

# ══════════════════════════════════════
# HELPER FUNCTIONS (Email)
# ══════════════════════════════════════
def send_email(to_email, subject, html_content):
    try:
        if not SENDGRID_API_KEY: return
        from sendgrid import SendGridAPIClient
        from sendgrid.helpers.mail import Mail

        sg  = SendGridAPIClient(SENDGRID_API_KEY)
        msg = Mail(
            from_email=SENDGRID_FROM_EMAIL,
            to_emails=to_email,
            subject=subject,
            html_content=html_content
        )
        sg.send(msg)
    except Exception as e:
        print(f"Email error: {e}")

def send_booking_confirmation(customer_email, customer_name, booking_ref, vehicle_name, start_date, end_date, amount):
    send_email(
        customer_email,
        f'Booking Confirmed — {booking_ref}',
        f"""
        <div style="font-family:sans-serif;max-width:480px;margin:auto;">
          <h2 style="color:#2563eb;">QuickRent</h2>
          <p>Hi {customer_name},</p>
          <p>Your booking is confirmed!</p>
          <table style="width:100%;border-collapse:collapse;margin:16px 0;">
            <tr><td style="padding:8px;color:#666;">Booking Ref</td><td style="padding:8px;font-weight:bold;">{booking_ref}</td></tr>
            <tr><td style="padding:8px;color:#666;">Vehicle</td><td style="padding:8px;">{vehicle_name}</td></tr>
            <tr><td style="padding:8px;color:#666;">Pick Up</td><td style="padding:8px;">{start_date}</td></tr>
            <tr><td style="padding:8px;color:#666;">Return</td><td style="padding:8px;">{end_date}</td></tr>
            <tr><td style="padding:8px;color:#666;">Total</td><td style="padding:8px;color:#2563eb;font-weight:bold;">₹{amount:,}</td></tr>
          </table>
          <p style="color:#666;font-size:12px;">— QuickRent Team</p>
        </div>"""
    )

# ══════════════════════════════════════
# UNIFIED LOGIN (ADMIN & CUSTOMER)
# ══════════════════════════════════════
@app.route('/login', methods=['GET', 'POST'])
@app.route('/customer/login', methods=['GET', 'POST'], endpoint='customer_login')
def login():
    customer_entry = request.endpoint == 'customer_login'
    shop_entry = not customer_entry and session.get('shop_entry', False)
    if request.method == 'GET':
        if 'shop_owner' in session:
            return redirect(url_for('shop_dashboard'))
        if 'user' in session and not shop_entry:
            return redirect(url_for('dashboard'))
        if 'customer' in session and not shop_entry:
            return redirect(url_for('customer_dashboard'))

    error, email, status = None, '', 200
    form_token = session.setdefault('login_form_token', token_urlsafe(24))
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        submitted_token = request.form.get('form_token', '')
        if not compare_digest(form_token.encode(), submitted_token.encode()):
            error, status = 'Please refresh this page and try again.', 400
        elif not email or not password:
            error, status = 'Enter your email and password.', 400
        else:
            try:
                auth_client = new_supabase()
                response = auth_client.auth.sign_in_with_password({'email': email, 'password': password})
                if not response.user or not response.session:
                    raise RuntimeError('Auth provider returned no usable session')
                user_id = response.user.id
                lookup = db if SUPABASE_SERVICE_ROLE_KEY else auth_client
                profile = lookup.table('profiles').select('role, customer_id').eq('id', user_id).execute()
                row = profile.data[0] if profile.data else {}
                if row.get('role') == 'admin' and not shop_entry:
                    account = {'id': user_id, 'email': email}
                    session_key, destination = 'user', 'dashboard'
                elif row.get('role') in ('owner', 'admin'):
                    if not app.config['MARKETPLACE_ENABLED']:
                        return render_template('login.html', customer_entry=customer_entry, email=email,
                            form_token=form_token, error='Storefront access is not enabled in this environment.'), 503
                    # Even staff entering through Shop Owner receive only an owner session.
                    store = complete_owner_setup(auth_client, response.user)
                    account = {'user_id': user_id, 'shop_id': store['id'] if store else None}
                    session_key, destination = 'shop_owner', 'shop_dashboard'
                elif row.get('role') == 'customer' and row.get('customer_id'):
                    if shop_entry:
                        return render_template('login.html', customer_entry=False, email=email,
                            form_token=form_token, error='Use your Shop Owner account to manage a storefront.'), 403
                    customer_id = row['customer_id']
                    customer = lookup.table('customers').select('name, email').eq('id', customer_id).execute()
                    account = {'id': customer_id, 'user_id': user_id, **customer.data[0]} if customer.data else None
                    session_key, destination = 'customer', 'customer_dashboard'
                else:
                    account = None
                if account:
                    resume_rider = rider_destination(session.get('rider_destination')) if session_key == 'customer' else None
                    session.clear()
                    session[session_key] = account
                    session['auth_expires'] = response.session.expires_at or int(time()) + response.session.expires_in
                    session['access_token'] = response.session.access_token
                    if resume_rider:
                        return redirect(resume_rider)
                    return redirect(url_for(destination))
                error, status = 'Your account setup is incomplete. Please contact QuickRent support.', 403
            except AuthApiError as exc:
                if exc.code == 'email_not_confirmed':
                    error, status = 'Confirm your email before signing in. Check your inbox or spam folder.', 403
                elif exc.status == 429:
                    error, status = 'Too many sign-in attempts. Please wait a moment and try again.', 429
                elif exc.code == 'invalid_credentials':
                    error, status = 'Email or password is incorrect.', 401
                else:
                    app.logger.warning('QuickRent sign-in provider returned HTTP %s', exc.status)
                    error, status = 'Sign-in is temporarily unavailable. Please try again.', 503
            except Exception:
                app.logger.exception('QuickRent sign-in could not complete')
                error, status = 'Sign-in is temporarily unavailable. Please try again.', 503

    return render_template('login.html', error=error, email=email, form_token=form_token,
                           customer_entry=customer_entry), status

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ══════════════════════════════════════
# CUSTOMER REGISTER & LOGOUT
# ══════════════════════════════════════
@app.route('/customer/register', methods=['GET', 'POST'])
def customer_register():
    if 'customer' in session: return redirect(url_for('customer_dashboard'))

    error, success, status, entered = None, None, 200, {}
    form_token = session.setdefault('signup_form_token', token_urlsafe(24))
    if request.method == 'POST':
        entered = {key: request.form.get(key, '').strip()[:limit] for key, limit in
                   (('name', 100), ('email', 254), ('phone', 32), ('city', 80))}
        submitted_token = request.form.get('form_token', '')
        if not compare_digest(form_token.encode(), submitted_token.encode()):
            return render_template('customer/register.html', error='Reload the form and try again.',
                                   success=None, form_token=form_token, entered=entered), 400
        if not SUPABASE_SERVICE_ROLE_KEY:
            return render_template('customer/register.html', success=None,
                                   error='New account registration is temporarily unavailable.',
                                   form_token=form_token, entered=entered), 503
        name, email, phone, city = (entered[key] for key in ('name', 'email', 'phone', 'city'))
        password = request.form.get('password', '')
        confirm  = request.form.get('confirm', '')

        if not all([name, email, password, confirm]):
            error, status = 'Name, email and password are required.', 400
        elif password != confirm:
            error, status = 'Passwords do not match.', 400
        elif not 8 <= len(password) <= 128:
            error, status = 'Use a password between 8 and 128 characters.', 400
        else:
            try:
                signup_client = new_supabase()
                auth_response = signup_client.auth.sign_up({'email': email, 'password': password})
                signed_up = auth_response.user
                if not signed_up or getattr(signed_up, 'identities', None) == []:
                    return render_template('customer/register.html', error=None, entered={}, form_token=form_token, success=
                        'If this email is eligible for registration, check your inbox for the confirmation link.')
                user_id = signed_up.id
                writer = signup_client if auth_response.session and not SUPABASE_SERVICE_ROLE_KEY else db

                customer_res = writer.table('customers').insert({
                    'name': name, 'email': email, 'phone': phone, 'city': city,
                    'total_rentals': 0, 'total_spent': 0
                }).execute()
                customer_id = customer_res.data[0]['id']

                writer.table('profiles').insert({
                    'id': user_id, 'role': 'customer', 'customer_id': customer_id
                }).execute()

                success = ('Account created. You can now sign in.' if auth_response.session else
                           'Check your email to confirm your account before signing in.')
            except Exception as e:
                error_msg = str(e)
                if 'already registered' in error_msg or 'already exists' in error_msg:
                    error = 'An account with this email already exists.'
                else:
                    app.logger.exception('Rider registration did not complete')
                    error, status = 'Registration could not be completed. Please try again.', 503

    return render_template('customer/register.html', error=error, success=success,
                           form_token=form_token, entered={} if success else entered), status

@app.route('/customer/logout')
def customer_logout():
    session.clear()
    return redirect(url_for('customer_login'))

# ══════════════════════════════════════
# SIDEBAR COMPONENT
# ══════════════════════════════════════
@app.route('/components/sidebar')
@login_required
def sidebar_component():
    return render_template('components/sidebar.html')

# ══════════════════════════════════════
# ADMIN PORTAL PAGES
# ══════════════════════════════════════
@app.get('/')
def role_home():
    return render_template('role_home.html')


@app.route('/dashboard')
@login_required
def dashboard():
    try:
        current_month = datetime.now().strftime('%Y-%m')
        # Fetch status-only rows once per collection instead of making seven
        # sequential count requests to Supabase for the dashboard cards.
        vehicles_res = db.table('vehicles').select('status').execute()
        booking_statuses = db.table('bookings').select('status').execute()
        vehicle_statuses = [v.get('status') for v in (vehicles_res.data or [])]
        booking_statuses = [b.get('status') for b in (booking_statuses.data or [])]

        recent_bookings = db.table('bookings')\
            .select('*, customers(name), vehicles(name, type)')\
            .order('created_at', desc=True).limit(5).execute()

        payments_res = db.table('payments').select('amount, status, created_at').execute()
        total_revenue = sum(p['amount'] for p in payments_res.data if p['status'] == 'paid') if payments_res.data else 0
        monthly_revenue = sum(
            p['amount'] for p in payments_res.data
            if p['status'] == 'paid' and p.get('created_at', '')[:7] == current_month
        ) if payments_res.data else 0

        return render_template('dashboard.html',
            total_vehicles=len(vehicle_statuses), total_revenue=total_revenue, monthly_revenue=monthly_revenue,
            available_vehicles=vehicle_statuses.count('available'), rented_vehicles=vehicle_statuses.count('rented'), maintenance_vehicles=vehicle_statuses.count('maintenance'),
            active_bookings=booking_statuses.count('active'), pending_bookings=booking_statuses.count('pending'), overdue_bookings=booking_statuses.count('overdue'),
            recent_bookings=recent_bookings.data or []
        )
    except Exception as e:
        print('Dashboard error:', e)
        return render_template('dashboard.html')

@app.route('/bookings')
@login_required
def bookings():
    try:
        status_filter = request.args.get('status', 'all')
        query = db.table('bookings').select('*, customers(name, phone), vehicles(name, type)').order('created_at', desc=True)
        if status_filter != 'all': query = query.eq('status', status_filter)
        bookings_res = query.execute()

        statuses = db.table('bookings').select('status').execute()
        status_values = [booking.get('status') for booking in (statuses.data or [])]
        counts = {key: status_values.count(key) for key in ('active', 'pending', 'overdue', 'completed')}
        counts['all'] = len(status_values)
        return render_template('bookings.html', bookings=bookings_res.data or [], counts=counts, active_filter=status_filter)
    except Exception as e:
        return render_template('bookings.html')

@app.route('/vehicles')
@login_required
def vehicles():
    try:
        type_filter = request.args.get('type', 'all')
        query = db.table('vehicles').select('*').order('created_at', desc=True)
        if type_filter in ['car', 'bike']: query = query.eq('type', type_filter)
        elif type_filter == 'unavailable': query = query.neq('status', 'available')
        vehicles_res = query.execute()
        return render_template('vehicles.html', vehicles=vehicles_res.data or [], active_filter=type_filter)
    except Exception as e:
        return render_template('vehicles.html')

@app.route('/customers')
@login_required
def customers():
    try:
        customers_res = db.table('customers').select('*').order('created_at', desc=True).execute()
        counts = {'total': len(customers_res.data or [])}
        return render_template('customers.html', customers=customers_res.data or [], counts=counts)
    except Exception as e:
        return render_template('customers.html')

@app.route('/payments')
@login_required
def payments():
    try:
        status_filter = request.args.get('status', 'all')
        query = db.table('payments').select('*, bookings(booking_ref), customers(name)').order('created_at', desc=True)
        if status_filter != 'all': query = query.eq('status', status_filter)
        payments_res = query.execute()

        all_payments = db.table('payments').select('amount, status').execute()
        total_collected = sum(p['amount'] for p in all_payments.data if p['status'] == 'paid') if all_payments.data else 0
        total_pending = sum(p['amount'] for p in all_payments.data if p['status'] == 'pending') if all_payments.data else 0

        return render_template('payments.html', payments=payments_res.data or [], active_filter=status_filter, total_collected=total_collected, total_pending=total_pending)
    except Exception as e:
        return render_template('payments.html')

@app.route('/analytics')
@login_required
def analytics():
    try:
        vehicles_res = db.table('vehicles').select('*').execute()
        bookings_res = db.table('bookings').select('status, vehicles(type)').execute()
        customers_res = db.table('customers').select('*').execute()
        payments_res = db.table('payments').select('amount, status, created_at').execute()

        total_revenue = sum(p['amount'] for p in payments_res.data if p['status'] == 'paid') if payments_res.data else 0

        monthly = {}
        for p in (payments_res.data or []):
            if p['status'] == 'paid' and p.get('created_at'):
                month = p['created_at'][:7]
                monthly[month] = monthly.get(month, 0) + p['amount']

        sorted_months = sorted(monthly.keys())
        chart_labels = [datetime.strptime(m, '%Y-%m').strftime('%b %Y') for m in sorted_months]
        chart_data = [monthly[m] for m in sorted_months]

        all_bookings = bookings_res.data or []
        type_counts = {'car': 0, 'bike': 0, 'scooter': 0}
        for b in all_bookings:
            if b.get('vehicles') and b['vehicles'].get('type'):
                t = b['vehicles']['type']
                type_counts[t] = type_counts.get(t, 0) + 1

        avg_booking = int(total_revenue / len(all_bookings)) if all_bookings else 0

        return render_template('analytics.html', total_revenue=total_revenue, total_bookings=len(all_bookings), total_vehicles=len(vehicles_res.data or []), total_customers=len(customers_res.data or []), avg_booking=avg_booking, chart_labels=chart_labels, chart_data=chart_data, type_car=type_counts['car'], type_bike=type_counts['bike'], type_scooter=type_counts['scooter'])
    except Exception as e:
        return render_template('analytics.html')

@app.route('/rentals')
@login_required
def rentals():
    try:
        active = db.table('bookings').select('*, vehicles(name, type), customers(name)').in_('status', ['active', 'pending']).order('created_at', desc=True).execute()
        past = db.table('bookings').select('*, vehicles(name, type), customers(name)').in_('status', ['completed', 'overdue']).order('created_at', desc=True).execute()
        return render_template('rentals.html', active_rentals=active.data or [], past_rentals=past.data or [])
    except Exception as e:
        return render_template('rentals.html')

@app.route('/settings')
@login_required
def settings(): return render_template('settings.html')

@app.route('/notifications')
@login_required
def notifications(): return render_template('notifications.html')

@app.route('/help')
@login_required
def help_page(): return render_template('help.html')

# ══════════════════════════════════════
# ADMIN API ROUTES
# ══════════════════════════════════════
def vehicle_coordinates(data):
    latitude, longitude = data.get('latitude'), data.get('longitude')
    if latitude in ('', None) and longitude in ('', None):
        return None, None
    try:
        latitude, longitude = float(latitude), float(longitude)
    except (TypeError, ValueError):
        raise ValueError('Enter both valid pickup coordinates, or leave both blank.')
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError('Pickup coordinates are outside the valid range.')
    return latitude, longitude

@app.route('/api/vehicles/add', methods=['POST'])
@login_required
def add_vehicle():
    data = request.get_json(silent=True) or {}
    try:
        if not data.get('name') or data.get('type') not in ('car', 'bike', 'scooter'):
            raise ValueError('Enter a vehicle name and valid type.')
        latitude, longitude = vehicle_coordinates(data)
        tier = data.get('tier', 'regular')
        body_style = data.get('body_style') or {'car': 'sedan', 'bike': 'motorcycle', 'scooter': 'scooter'}[data['type']]
        valid_styles = {'car': ('suv', 'sedan', 'hatchback'), 'bike': ('motorcycle',), 'scooter': ('scooter',)}
        if tier not in ('regular', 'premium') or body_style not in valid_styles[data['type']]:
            raise ValueError('Choose a valid vehicle class and body style.')
        result = db.table('vehicles').insert({
            'name': data['name'], 'type': data['type'], 'brand': data.get('brand', ''),
            'year': data.get('year'), 'fuel': data.get('fuel', 'Petrol'),
            'daily_rate': data['daily_rate'], 'status': 'available',
            'latitude': latitude, 'longitude': longitude, 'tier': tier, 'body_style': body_style
        }).execute()
        return jsonify({'success': True, 'vehicle': result.data})
    except (KeyError, ValueError) as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/customers/add', methods=['POST'])
@login_required
def add_customer():
    data = request.json
    result = db.table('customers').insert({
        'name': data['name'], 'email': data['email'], 'phone': data.get('phone', ''), 'city': data.get('city', '')
    }).execute()
    return jsonify({'success': True, 'customer': result.data})

@app.route('/api/customers/create-with-password', methods=['POST'])
@login_required
def create_customer_with_password():
    if not SUPABASE_SERVICE_ROLE_KEY:
        return jsonify({'success': False, 'error': 'New account registration is temporarily unavailable.'}), 503

    data = request.json
    if not data.get('password') or len(data['password']) < 8: return jsonify({'success': False, 'error': 'Password must be at least 8 characters'})
    try:
        auth_response = new_supabase().auth.sign_up({'email': data['email'], 'password': data['password']})
        if not auth_response.user or getattr(auth_response.user, 'identities', None) == []:
            return jsonify({'success': False, 'error': 'Account setup could not be completed.'}), 409
        customer_res = db.table('customers').insert({'name': data['name'], 'email': data['email'], 'phone': data.get('phone', ''), 'city': data.get('city', ''), 'total_rentals': 0, 'total_spent': 0}).execute()
        db.table('profiles').insert({'id': auth_response.user.id, 'role': 'customer', 'customer_id': customer_res.data[0]['id']}).execute()
        return jsonify({'success': True, 'customer': customer_res.data[0]})
    except Exception as e:
        return jsonify({'success': False, 'error': 'Account exists or database error.'})

@app.route('/api/bookings/add', methods=['POST'])
@login_required
def add_booking():
    data = request.json
    ref = 'BK-' + ''.join(random.choices(string.digits, k=4))
    result = db.table('bookings').insert({
        'booking_ref': ref, 'customer_id': data['customer_id'], 'vehicle_id': data['vehicle_id'],
        'start_date': data['start_date'], 'end_date': data['end_date'], 'total_amount': data['total_amount'],
        'status': 'pending', 'payment_status': 'pending'
    }).execute()
    db.table('vehicles').update({'status': 'rented'}).eq('id', data['vehicle_id']).execute()
    return jsonify({'success': True, 'booking': result.data})

@app.route('/api/payments/add', methods=['POST'])
@login_required
def add_payment():
    try:
        data = request.json
        ref = '#TXN-' + ''.join(random.choices(string.digits, k=4))
        cust_id = data.get('customer_id') if data.get('customer_id') != '' else None
        result = db.table('payments').insert({
            'transaction_ref': ref, 'booking_id': data['booking_id'], 'customer_id': cust_id,
            'amount': data['amount'], 'method': data['method'], 'status': 'paid'
        }).execute()
        db.table('bookings').update({'payment_status': 'paid', 'payment_method': data['method']}).eq('id', data['booking_id']).execute()
        return jsonify({'success': True, 'payment': result.data})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/customers/list')
@login_required
def list_customers():
    res = db.table('customers').select('id, name').order('name').execute()
    return jsonify({'customers': res.data or []})

@app.route('/api/vehicles/list')
@login_required
def list_vehicles():
    res = db.table('vehicles').select('id, name, type, daily_rate').eq('status', 'available').order('name').execute()
    return jsonify({'vehicles': res.data or []})

@app.route('/api/vehicles/<vehicle_id>', methods=['GET'])
@login_required
def get_vehicle(vehicle_id):
    res = db.table('vehicles').select('*').eq('id', vehicle_id).execute()
    return jsonify({'vehicle': res.data[0]}) if res.data else (jsonify({'error': 'Not found'}), 404)

@app.route('/api/vehicles/<vehicle_id>/update', methods=['POST'])
@login_required
def update_vehicle(vehicle_id):
    data = request.get_json(silent=True) or {}
    try:
        if not data.get('name') or data.get('type') not in ('car', 'bike', 'scooter') or data.get('status') not in ('available', 'rented', 'maintenance'):
            raise ValueError('Enter a vehicle name, type, and valid status.')
        latitude, longitude = vehicle_coordinates(data)
        tier = data.get('tier', 'regular')
        body_style = data.get('body_style') or {'car': 'sedan', 'bike': 'motorcycle', 'scooter': 'scooter'}[data['type']]
        valid_styles = {'car': ('suv', 'sedan', 'hatchback'), 'bike': ('motorcycle',), 'scooter': ('scooter',)}
        if tier not in ('regular', 'premium') or body_style not in valid_styles[data['type']]:
            raise ValueError('Choose a valid vehicle class and body style.')
        db.table('vehicles').update({'name': data['name'], 'type': data['type'], 'brand': data.get('brand', ''), 'year': data.get('year'), 'fuel': data.get('fuel', 'Petrol'), 'daily_rate': data['daily_rate'], 'status': data['status'], 'latitude': latitude, 'longitude': longitude, 'tier': tier, 'body_style': body_style}).eq('id', vehicle_id).execute()
        return jsonify({'success': True})
    except (KeyError, ValueError) as e:
        return jsonify({'success': False, 'error': str(e)}), 400

@app.route('/api/vehicles/<vehicle_id>/delete', methods=['POST'])
@login_required
def delete_vehicle(vehicle_id):
    db.table('bookings').update({'vehicle_id': None}).eq('vehicle_id', vehicle_id).execute()
    db.table('vehicles').delete().eq('id', vehicle_id).execute()
    return jsonify({'success': True})

@app.route('/api/customers/<customer_id>', methods=['GET'])
@login_required
def get_customer(customer_id):
    res = db.table('customers').select('*').eq('id', customer_id).execute()
    if not res.data: return jsonify({'error': 'Not found'}), 404
    bookings = db.table('bookings').select('*, vehicles(name, type)').eq('customer_id', customer_id).order('created_at', desc=True).execute()
    return jsonify({'customer': res.data[0], 'bookings': bookings.data or []})

@app.route('/api/customers/<customer_id>/update', methods=['POST'])
@login_required
def update_customer(customer_id):
    data = request.json
    db.table('customers').update({'name': data['name'], 'email': data['email'], 'phone': data.get('phone', ''), 'city': data.get('city', '')}).eq('id', customer_id).execute()
    return jsonify({'success': True})

@app.route('/api/customers/<customer_id>/delete', methods=['POST'])
@login_required
def delete_customer(customer_id):
    db.table('payments').delete().eq('customer_id', customer_id).execute()
    db.table('bookings').update({'customer_id': None}).eq('customer_id', customer_id).execute()
    db.table('customers').delete().eq('id', customer_id).execute()
    return jsonify({'success': True})

@app.route('/api/bookings/<booking_id>', methods=['GET'])
@login_required
def get_booking(booking_id):
    res = db.table('bookings').select('*, customers(name, phone), vehicles(name, type)').eq('id', booking_id).execute()
    return jsonify({'booking': res.data[0]}) if res.data else (jsonify({'error': 'Not found'}), 404)

@app.route('/api/bookings/<booking_id>/status', methods=['POST'])
@login_required
def update_booking_status(booking_id):
    new_status = request.json['status']
    db.table('bookings').update({'status': new_status}).eq('id', booking_id).execute()
    booking = db.table('bookings').select('vehicle_id').eq('id', booking_id).execute()
    if booking.data and booking.data[0].get('vehicle_id'):
        if new_status == 'completed': db.table('vehicles').update({'status': 'available'}).eq('id', booking.data[0]['vehicle_id']).execute()
        if new_status == 'active': db.table('vehicles').update({'status': 'rented'}).eq('id', booking.data[0]['vehicle_id']).execute()
    return jsonify({'success': True})

@app.route('/api/bookings/<booking_id>/delete', methods=['POST'])
@login_required
def delete_admin_booking(booking_id):
    booking = db.table('bookings').select('vehicle_id, status').eq('id', booking_id).execute()
    if booking.data and booking.data[0].get('vehicle_id') and booking.data[0]['status'] in ['active', 'pending']:
        db.table('vehicles').update({'status': 'available'}).eq('id', booking.data[0]['vehicle_id']).execute()
    db.table('payments').delete().eq('booking_id', booking_id).execute()
    db.table('bookings').delete().eq('id', booking_id).execute()
    return jsonify({'success': True})

# ══════════════════════════════════════
# CUSTOMER PORTAL PAGES
# ══════════════════════════════════════
def recorded_spend(bookings):
    # The booking's server-stored payment state is the authoritative UI state.
    total = Decimal('0')
    for booking in bookings:
        if booking.get('payment_status') != 'paid':
            continue
        try:
            amount = Decimal(str(booking.get('total_amount')))
            if amount.is_finite() and amount >= 0:
                total += amount
        except (InvalidOperation, TypeError, ValueError):
            continue
    return total


@app.route('/customer/dashboard')
def customer_dashboard():
    if not session.get('customer'):
        return render_template('customer/dashboard.html',
            active_bookings=[], past_bookings=[], total_spent=0, total_bookings=0, current_page='home')
    try:
        customer_id = session['customer']['id']
        bookings = db.table('bookings').select('*, vehicles(name, type, daily_rate, brand, year)').eq('customer_id', customer_id).order('created_at', desc=True).execute()
        active_bookings = [b for b in (bookings.data or []) if b['status'] in ['active', 'pending']]
        past_bookings   = [b for b in (bookings.data or []) if b['status'] in ['completed', 'overdue', 'cancelled']]
        total_spent = recorded_spend(bookings.data or [])
        return render_template('customer/dashboard.html', active_bookings=active_bookings, past_bookings=past_bookings, total_spent=total_spent, total_bookings=len(bookings.data or []), current_page='home')
    except Exception:
        app.logger.exception('Could not load customer home bookings')
        return render_template('customer/dashboard.html', active_bookings=[], past_bookings=[], total_spent=0,
                               total_bookings=0, current_page='home', booking_data_unavailable=True)

@app.route('/api/customer/nearby-shops', methods=['GET', 'POST'])
def customer_nearby_shops():
    if getattr(g, 'login_expired', False):
        return require_sign_in('customer_login')
    directory = (lambda: published_shops(public_database())) if app.config['MARKETPLACE_ENABLED'] else None
    response = app.make_response(local_shops.search(directory))
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@app.get('/customer/explore')
def explore():
    return render_template('customer/explore.html', current_page='vehicles')


@app.route('/customer/vehicles')
def customer_vehicles():
    if not session.get('customer'):
        if identifier(request.args.get('vehicle_id')):
            return require_sign_in('customer_login')
        if not app.config['MARKETPLACE_ENABLED']:
            return redirect(url_for('explore'))
        kind = request.args.get('type')
        if kind in {'car', 'bike', 'scooter'}:
            return redirect(url_for('marketplace', type=kind))
        if request.args.get('body_style') in {'motorcycle', 'scooter'}:
            return redirect(url_for('marketplace', type='bike' if request.args['body_style'] == 'motorcycle' else 'scooter'))
        if request.args.get('tier') in {'regular', 'premium'} or request.args.get('body_style') in {'suv', 'sedan', 'hatchback'}:
            return redirect(url_for('marketplace', type='car'))
        return redirect(url_for('marketplace'))
    def filter_for(name, allowed):
        selection = request.args.get(name, 'all')
        return selection if selection in allowed else 'all'

    type_filter = filter_for('type', {'car', 'bike', 'scooter'})
    status_filter = filter_for('status', {'available'})
    tier_filter = filter_for('tier', {'regular', 'premium'})
    body_style_filter = filter_for('body_style', {'suv', 'sedan', 'hatchback', 'motorcycle', 'scooter'})
    focus_vehicle = request.args.get('vehicle_id')
    context = dict(type_filter=type_filter, status_filter=status_filter, tier_filter=tier_filter,
                   body_style_filter=body_style_filter, current_page='vehicles',
                   focus_vehicle=focus_vehicle if identifier(focus_vehicle) else None)

    try:
        query = db.table('vehicles').select('*').order('name')
        if context['focus_vehicle']:
            query = query.eq('id', context['focus_vehicle'])
        if type_filter != 'all':
            query = query.eq('type', type_filter)
        if status_filter == 'available':
            query = query.eq('status', 'available')
        if tier_filter != 'all':
            query = query.eq('type', 'car')
        rows = query.execute().data or []
        managed_shops = {row['shop_id'] for row in rows if row.get('shop_id')}
        if managed_shops:
            # Only the verified legacy fleet is available while upgrading the schema.
            table, visible = (('marketplace_shops', 'is_published') if app.config['MARKETPLACE_ENABLED']
                              else ('shops', 'is_verified'))
            published = db.table(table).select('id').in_('id', list(managed_shops)).eq(visible, True).execute().data or []
            visible_shops = {str(shop['id']) for shop in published}
            rows = [row for row in rows if not row.get('shop_id') or str(row['shop_id']) in visible_shops]
        customer_fields = {'id', 'name', 'type', 'status', 'daily_rate', 'brand', 'year', 'fuel',
                           'latitude', 'longitude', 'lat', 'lng', 'location_lat', 'location_lng',
                           'tier', 'body_style', 'shop_id'}
        rows = [{key: value for key, value in row.items() if key in customer_fields} for row in rows]
        missing_categories = rows and (
            (tier_filter != 'all' and 'tier' not in rows[0]) or
            (body_style_filter != 'all' and 'body_style' not in rows[0]))
        if tier_filter != 'all':
            rows = [row for row in rows if row.get('tier') == tier_filter]
        if body_style_filter != 'all':
            rows = [row for row in rows if row.get('body_style') == body_style_filter]
        message = 'This catalog does not have category data yet. Try All vehicles.' if missing_categories else None
        return render_template('customer/vehicles.html', vehicles=rows, catalog_message=message, **context)
    except Exception:
        app.logger.exception('Could not load the customer catalog')
        return render_template('customer/vehicles.html', vehicles=[], catalog_message=
                               'The vehicle catalog is temporarily unavailable. Please try again.', **context), 503

BOOKING_FILTERS = {
    'all': 'All bookings',
    'pending': 'Pending',
    'active': 'Active',
    'completed': 'Completed',
    'cancelled': 'Cancelled',
    'overdue': 'Overdue',
}

def rider_booking_state(booking):
    status = booking.get('status')
    payment_status = booking.get('payment_status')
    managed = bool((booking.get('vehicles') or {}).get('shop_id'))
    paid = payment_status == 'paid'
    allowed_states = ('active',) if managed else ('pending', 'active', 'overdue')
    can_pay = payment_status in (None, 'pending', 'failed') and status in allowed_states
    can_cancel = (status == 'pending' and payment_status == 'pending') if managed else (
        status in ('pending', 'active') and payment_status in (None, 'pending')
    )
    if status == 'pending' and managed:
        label, next_step = 'Awaiting shop approval', 'The shop needs to accept your request before you can pay.'
    elif status == 'active':
        label, next_step = ('Accepted' if managed else 'Active'), (
            'Payment recorded. Check the booking for your pickup and return details.' if paid
            else 'Your request was accepted. Open the booking to review the total and pay.'
        )
    elif status == 'pending':
        label, next_step = 'Pending', 'Open the booking to check its details.'
    elif status == 'completed':
        label, next_step = 'Completed', 'View the booking details and, if paid, the receipt.'
    elif status == 'cancelled':
        label, next_step = 'Cancelled', 'No further payment is due for this booking.'
    elif status == 'overdue':
        label, next_step = 'Return overdue', 'Contact the rental shop to arrange the return.'
    else:
        label, next_step = 'Status unavailable', 'Open the booking for details.'
    return {'label': label, 'next_step': next_step, 'paid': paid,
            'can_pay': can_pay, 'can_cancel': can_cancel, 'managed': managed}

@app.route('/customer/bookings')
@customer_login_required
def customer_bookings():
    status = request.args.get('status', 'all')
    if status not in BOOKING_FILTERS:
        status = 'all'
    context = {'active_filter': status, 'status_filters': BOOKING_FILTERS, 'current_page': 'bookings'}
    try:
        customer_id = session['customer']['id']
        query = db.table('bookings').select('*, vehicles(*)').eq('customer_id', customer_id).order('created_at', desc=True)
        if status != 'all':
            query = query.eq('status', status)
        rows = query.execute().data or []
        for row in rows:
            row['rider_state'] = rider_booking_state(row)
        return render_template('customer/bookings.html', bookings=rows, **context)
    except Exception:
        app.logger.exception('Could not load customer bookings')
        return render_template('customer/bookings.html', bookings=[], booking_error=
                               'Bookings are temporarily unavailable. Try again without submitting another request.', **context), 503

def rental_dates(booking):
    """Database dates identify local rental days, not promised handover times."""
    try:
        start = date.fromisoformat(booking['start_date'])
        end = date.fromisoformat(booking['end_date'])
    except (KeyError, TypeError, ValueError):
        return None
    return (start, end) if start <= end else None


def owned_booking(booking_id, columns):
    rows = (db.table('bookings').select(columns).eq('id', booking_id)
            .eq('customer_id', session['customer']['id']).limit(1).execute().data)
    return rows[0] if rows else None


@app.get('/customer/booking/<booking_id>/dates.ics')
@customer_login_required
def customer_booking_calendar(booking_id):
    try:
        booking = owned_booking(booking_id, 'id,status,start_date,end_date')
    except Exception:
        app.logger.exception('Could not load rental dates')
        return render_template('customer/data_unavailable.html', title='Rental dates',
                               retry_url=request.path, current_page='bookings'), 503
    if not booking:
        return redirect(url_for('customer_bookings'))
    dates = rental_dates(booking)
    if booking.get('status') != 'active' or not dates:
        return redirect(url_for('customer_booking_detail', booking_id=booking_id, calendar='unavailable'))
    # One-day, timezone-independent entries. Only fixed labels and dates leave QuickRent.
    # A DATE event with no DTEND is exactly one calendar day under RFC 5545.
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//QuickRent//Rental dates//EN',
             'CALSCALE:GREGORIAN']
    for action, day in zip(('Pickup', 'Return'), dates):
        event_id = uuid5(NAMESPACE_URL, f'quickrent:booking:{booking["id"]}:{action}')
        lines.extend(['BEGIN:VEVENT', f'UID:{event_id}@quickrent', f'DTSTAMP:{stamp}',
                      f'DTSTART;VALUE=DATE:{day.isoformat().replace("-", "")}',
                      f'SUMMARY:QuickRent rental: {action}', 'CLASS:PRIVATE', 'TRANSP:TRANSPARENT',
                      'END:VEVENT'])
    lines.append('END:VCALENDAR')
    return '\r\n'.join(lines) + '\r\n', 200, {
        'Content-Type': 'text/calendar; charset=utf-8',
        'Content-Disposition': 'attachment; filename="quickrent-rental-dates.ics"',
    }


@app.route('/customer/booking/<booking_id>')
@customer_login_required
def customer_booking_detail(booking_id):
    try:
        booking = owned_booking(booking_id, '*, vehicles(id,name,type,shop_id,brand,year,fuel)')
        if not booking:
            return redirect(url_for('customer_bookings'))
    except Exception:
        app.logger.exception('Could not load booking details')
        return render_template('customer/data_unavailable.html', title='Booking details', retry_url=request.path,
                               current_page='bookings'), 503

    return render_template('customer/booking_detail.html', booking=booking, trip_dates=rental_dates(booking),
                           total=booking.get('total_amount') or 0, rider_state=rider_booking_state(booking),
                           current_page='bookings')

@app.route('/customer/profile', methods=['GET', 'POST'])
@customer_login_required
def customer_profile():
    cid = session['customer']['id']
    if request.method == 'POST':
        data = request.form
        db.table('customers').update({
            'name': data.get('name'), 'phone': data.get('phone'), 'city': data.get('city'),
            'license_number': data.get('license_number'), 'license_expiry': data.get('license_expiry') or None,
            'preferred_payment': data.get('preferred_payment'), 'profile_complete': True
        }).eq('id', cid).execute()
        if data.get('name'):
            session['customer']['name'] = data.get('name')
            session.modified = True
        return redirect(url_for('customer_profile') + '?saved=1')
        
    customer = db.table('customers').select('*').eq('id', cid).execute()
    bookings = db.table('bookings').select('*').eq('customer_id', cid).execute()
    total_spent = recorded_spend(bookings.data or [])
    
    return render_template('customer/profile.html', customer=customer.data[0] if customer.data else session['customer'], total_bookings=len(bookings.data or []), total_spent=total_spent, saved=request.args.get('saved'), current_page='profile')

@app.route('/customer/wishlist')
@customer_login_required
def customer_wishlist():
    cid = session['customer']['id']
    context = dict(wishlist=[], all_vehicles=[], wishlisted_ids=[], current_page='vehicles',
                   show_local_saves=app.config['MARKETPLACE_ENABLED'])
    try:
        saved = db.table('wishlists').select('*, vehicles(id,name,type,daily_rate,fuel,year,status,shop_id)').eq(
            'customer_id', cid).execute().data or []
        if app.config['MARKETPLACE_ENABLED']:
            catalog = public_database()
            managed_ids = [row['vehicle_id'] for row in saved if row.get('vehicles') and row['vehicles'].get('shop_id')]
            visible = {str(row['id']) for row in (catalog.table('marketplace_vehicles').select('id').in_(
                'id', managed_ids).execute().data or [])} if managed_ids else set()
            for row in saved:
                listing = row.get('vehicles')
                if listing and listing.get('shop_id') and str(row['vehicle_id']) not in visible:
                    row['vehicles'] = None
            context['all_vehicles'] = catalog.table('marketplace_vehicles').select('id,name,daily_rate').eq(
                'status', 'available').order('name').limit(40).execute().data or []
        context['wishlist'] = saved
        context['wishlisted_ids'] = [row['vehicle_id'] for row in saved]
        return render_template('customer/wishlist.html', **context)
    except Exception:
        app.logger.exception('Could not load account saves')
        return render_template('customer/wishlist.html', **context, wishlist_error=
                               'Account saves are temporarily unavailable. You can still view saves from this device.'), 503


@app.route('/customer/reviews')
@customer_login_required
def customer_reviews():
    cid = session['customer']['id']
    try:
        completed = db.table('bookings').select('*, vehicles(id,name,type)').eq('customer_id', cid).eq('status', 'completed').execute()
        existing = db.table('reviews').select('*').eq('customer_id', cid).execute()
    except Exception:
        app.logger.exception('Could not load customer reviews')
        return render_template('customer/data_unavailable.html', title='Your reviews', retry_url=request.path,
                               current_page='profile'), 503
    reviewed_booking_ids = [r['booking_id'] for r in (existing.data or [])]
    return render_template('customer/reviews.html', completed=completed.data or [], existing_reviews=existing.data or [], reviewed_booking_ids=reviewed_booking_ids, current_page='profile')

@app.route('/customer/invoices')
@customer_login_required
def customer_invoices():
    cid = session['customer']['id']
    try:
        bookings = db.table('bookings').select('*, vehicles(name,type)').eq('customer_id', cid).eq(
            'payment_status', 'paid').order('created_at', desc=True).execute()
    except Exception:
        app.logger.exception('Could not load customer receipts')
        return render_template('customer/data_unavailable.html', title='Receipts', retry_url=request.path,
                               current_page='bookings'), 503
    return render_template('customer/invoices.html', bookings=bookings.data or [], current_page='bookings')

@app.route('/customer/invoice/<booking_id>/pdf')
@customer_login_required
def download_invoice(booking_id):
    cid = session['customer']['id']
    try:
        booking = db.table('bookings').select('*, vehicles(name,type,daily_rate), customers(name,email,phone)').eq(
            'id', booking_id).eq('customer_id', cid).eq('payment_status', 'paid').execute()
    except Exception:
        app.logger.exception('Could not load paid booking receipt')
        return render_template('customer/data_unavailable.html', title='Receipt', retry_url=request.path,
                               current_page='bookings'), 503
    if not booking.data:
        return redirect(url_for('customer_invoices'))
    b = booking.data[0]
    
    try:
        days = (datetime.strptime(b['end_date'], '%Y-%m-%d') - datetime.strptime(b['start_date'], '%Y-%m-%d')).days
        if days == 0: days = 1
    except: days = 1
        
    invoice_vehicle = b.get('vehicles') or {}
    invoice_customer = b.get('customers') or {}
    total = float(b.get('total_amount') or 0)
    safe = lambda value: str(value).encode('ascii', 'replace').decode('ascii').replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    rows = [
        'RENTAL RECEIPT',
        f'Receipt generated: {datetime.now().strftime("%d %b %Y")}',
        f'Booking reference: {b.get("booking_ref", "-")}',
        f'Customer: {invoice_customer.get("name", session["customer"].get("name", "Customer"))}',
        f'Email: {invoice_customer.get("email", session["customer"].get("email", "-"))}',
        f'Vehicle: {invoice_vehicle.get("name", "Vehicle rental")}',
        f'Pickup: {b.get("start_date", "-")}',
        f'Return: {b.get("end_date", "-")}',
        f'Rental duration: {days} day(s)',
        f'Total: INR {total:,.2f}',
        f'Payment status: {b.get("payment_status", "pending")}',
        'Thank you for choosing QuickRent.',
    ]
    content_lines = ['BT', '/F2 20 Tf', '50 740 Td', '(QuickRent) Tj', '/F1 12 Tf', '0 -32 Td']
    for index, row in enumerate(rows):
        if index:
            content_lines.append('0 -25 Td')
        if row == 'RENTAL RECEIPT':
            content_lines.append('/F2 14 Tf')
        elif index > 0:
            content_lines.append('/F1 11 Tf')
        content_lines.append(f'({safe(row)}) Tj')
    content_lines.append('ET')
    content = ('\n'.join(content_lines) + '\n').encode('ascii')
    pdf_objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>',
        b'<< /Length ' + str(len(content)).encode('ascii') + b' >>\nstream\n' + content + b'endstream',
    ]
    pdf = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for index, obj in enumerate(pdf_objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f'{index} 0 obj\n'.encode('ascii') + obj + b'\nendobj\n')
    xref_offset = len(pdf)
    pdf.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode('ascii'))
    for offset in offsets[1:]:
        pdf.extend(f'{offset:010d} 00000 n \n'.encode('ascii'))
    pdf.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n'.encode('ascii'))
    filename = secure_filename(f'receipt-{b.get("booking_ref", "QuickRent")}.pdf')
    return app.response_class(bytes(pdf), mimetype='application/pdf', headers={'Content-Disposition': f'attachment; filename="{filename}"'})

# ══════════════════════════════════════
# CUSTOMER API ROUTES (Booking, Canceling, etc.)
# ══════════════════════════════════════
@app.route('/api/customer/bookings/create', methods=['POST'])
@customer_login_required
def customer_create_booking():
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'success': False, 'error': 'Choose a vehicle and rental dates.'}), 400
        customer_id = session['customer']['id']
        try:
            start_date = datetime.strptime(data.get('start_date', ''), '%Y-%m-%d').date()
            end_date = datetime.strptime(data.get('end_date', ''), '%Y-%m-%d').date()
        except (TypeError, ValueError):
            return jsonify({'success': False, 'error': 'Choose valid rental dates.'}), 400
        from zoneinfo import ZoneInfo
        if start_date < datetime.now(ZoneInfo('Asia/Kolkata')).date() or end_date <= start_date:
            return jsonify({'success': False, 'error': 'Choose a future pickup date and a later return date.'}), 400
        if not identifier(data.get('vehicle_id')):
            return jsonify({'success': False, 'error': 'Choose a vehicle to continue.'}), 400

        vehicle = db.table('vehicles').select('*').eq('id', data['vehicle_id']).execute()
        
        if not vehicle.data: return jsonify({'success': False, 'error': 'Vehicle not found'}), 404
        if vehicle.data[0]['status'] != 'available': return jsonify({'success': False, 'error': 'Vehicle is no longer available'}), 400

        route_fields = ('pickup_location', 'dropoff_location', 'pickup_latitude', 'pickup_longitude', 'dropoff_latitude', 'dropoff_longitude', 'distance_km')
        if any(data.get(field) is not None for field in route_fields):
            try:
                if not str(data.get('pickup_location') or '').strip() or not str(data.get('dropoff_location') or '').strip():
                    raise ValueError('Missing pickup or drop-off label')
                pickup_lat = float(data['pickup_latitude'])
                pickup_lng = float(data['pickup_longitude'])
                dropoff_lat = float(data['dropoff_latitude'])
                dropoff_lng = float(data['dropoff_longitude'])
                distance_km = float(data['distance_km'])
                duration_value = data.get('estimated_duration_minutes')
                duration_minutes = int(duration_value) if duration_value is not None else None
                if not (-90 <= pickup_lat <= 90 and -180 <= pickup_lng <= 180 and
                        -90 <= dropoff_lat <= 90 and -180 <= dropoff_lng <= 180 and 0 <= distance_km <= 50000):
                    raise ValueError('Out-of-range coordinates or distance')
                if duration_minutes is not None and not 0 <= duration_minutes <= 100000:
                    raise ValueError('Out-of-range route duration')
            except (KeyError, TypeError, ValueError):
                return jsonify({'success': False, 'error': 'Choose valid pickup and drop-off points.'}), 400
        else:
            pickup_lat = pickup_lng = dropoff_lat = dropoff_lng = distance_km = None
            duration_minutes = None

        if vehicle.data[0].get('shop_id'):
            if not app.config['MARKETPLACE_ENABLED']:
                return jsonify(success=False, error='Shop bookings are being updated. Please retry shortly.'), 503
            if not session.get('access_token'):
                return jsonify({'success': False, 'error': 'Sign in again to book this vehicle.'}), 401
            if pickup_lat is None:
                return jsonify({'success': False, 'error': 'Choose pickup and drop-off points.'}), 400
            booked = user_database().rpc('create_marketplace_booking', {
                'vehicle_key': data['vehicle_id'], 'pickup_date': start_date.isoformat(),
                'return_date': end_date.isoformat(),
                'route': {key: data.get(key) for key in (*route_fields, 'estimated_duration_minutes')},
            }).execute().data
            if not isinstance(booked, dict):
                raise RuntimeError('Booking provider returned an unexpected result')
            return jsonify(booked), 201 if booked.get('success') else 409

        ref = 'BK-' + ''.join(random.choices(string.digits, k=4))
        rental_days = (end_date - start_date).days
        total_amount = round(rental_days * float(vehicle.data[0]['daily_rate']), 2)
        db.table('bookings').insert({
            'booking_ref': ref, 'customer_id': customer_id, 'vehicle_id': data['vehicle_id'],
            'start_date': start_date.isoformat(), 'end_date': end_date.isoformat(), 'total_amount': total_amount,
            'status': 'pending', 'payment_status': 'pending',
            **({
                'pickup_location': data.get('pickup_location'), 'dropoff_location': data.get('dropoff_location'),
                'pickup_latitude': pickup_lat, 'pickup_longitude': pickup_lng,
                'dropoff_latitude': dropoff_lat, 'dropoff_longitude': dropoff_lng,
                'distance_km': distance_km, 'estimated_duration_minutes': duration_minutes,
            } if pickup_lat is not None else {}),
        }).execute()
        db.table('vehicles').update({'status': 'rented'}).eq('id', data['vehicle_id']).execute()
        return jsonify({'success': True, 'booking_ref': ref, 'total_amount': total_amount})
    except Exception:
        app.logger.exception('Could not create rental booking')
        return jsonify({'success': False, 'error': 'Could not save this booking. Check My Bookings before trying again.'}), 503

@app.route('/api/customer/bookings/<booking_id>/cancel', methods=['POST'])
@customer_login_required
def customer_cancel_booking(booking_id):
    if not request.is_json or not identifier(booking_id):
        return jsonify({'success': False, 'error': 'Open the booking to cancel it.'}), 400
    try:
        cid = session['customer']['id']
        booking = db.table('bookings').select('customer_id, vehicle_id, status, booking_ref, payment_status, vehicles(*)').eq(
            'id', booking_id).eq('customer_id', cid).execute()
        if not booking.data:
            return jsonify({'success': False, 'error': 'Booking not found.'}), 404
        b = booking.data[0]
        state = rider_booking_state(b)
        if not state['can_cancel']:
            return jsonify({'success': False, 'error': 'This booking cannot be cancelled here. Contact the rental shop for help.'}), 409
        if state['managed']:
            if not session.get('access_token'):
                return jsonify({'success': False, 'error': 'Sign in again to cancel this request.'}), 401
            cancelled = user_database().rpc('cancel_marketplace_booking', {'booking_key': booking_id}).execute().data
            if not cancelled:
                return jsonify({'success': False, 'error': 'The booking changed. Refresh before trying again.'}), 409
            return jsonify({'success': True})

        # Preserve legacy rentals, but do not cancel a booking that changed or got paid mid-request.
        change = db.table('bookings').update({'status': 'cancelled'}).eq('id', booking_id).eq(
            'customer_id', cid).eq('status', b['status'])
        change = change.is_('payment_status', 'null') if b.get('payment_status') is None else change.eq('payment_status', 'pending')
        if not change.execute().data:
            return jsonify({'success': False, 'error': 'The booking changed. Refresh before trying again.'}), 409
        if b.get('vehicle_id'):
            still_booked = db.table('bookings').select('id').eq('vehicle_id', b['vehicle_id']).in_(
                'status', ['pending', 'active', 'overdue']).limit(1).execute().data
            if not still_booked:
                db.table('vehicles').update({'status': 'available'}).eq('id', b['vehicle_id']).eq('status', 'rented').execute()
        return jsonify({'success': True})
    except Exception:
        app.logger.exception('Could not cancel customer booking')
        return jsonify({'success': False, 'error': 'Cancellation could not be confirmed. Refresh your bookings before retrying.'}), 503

@app.route('/api/customer/bookings/<booking_id>/extend', methods=['POST'])
@customer_login_required
def extend_booking(booking_id):
    cid = session['customer']['id']
    data = request.json
    new_end = data.get('new_end_date')
    booking = db.table('bookings').select('*, vehicles(*)').eq('id', booking_id).eq('customer_id', cid).execute()
    if not booking.data: return jsonify({'success': False, 'error': 'Not found'})
    b = booking.data[0]
    if (b.get('vehicles') or {}).get('shop_id'):
        return jsonify({'success': False, 'error': 'Contact the shop to request an extension.'}), 409

    try:
        old_days = (datetime.strptime(b['end_date'], '%Y-%m-%d') - datetime.strptime(b['start_date'], '%Y-%m-%d')).days
        new_days = (datetime.strptime(new_end, '%Y-%m-%d') - datetime.strptime(b['start_date'], '%Y-%m-%d')).days
        if new_days <= old_days: return jsonify({'success': False, 'error': 'New date must be after current end date'})
        
        daily = b['vehicles']['daily_rate']
        extra_amount = (new_days - old_days) * daily * 1.18
        new_total = round(b['total_amount'] + extra_amount, 2)
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})
        
    db.table('bookings').update({'end_date': new_end, 'total_amount': new_total}).eq('id', booking_id).execute()
    return jsonify({'success': True, 'new_total': new_total})

@app.route('/api/customer/wishlist/toggle', methods=['POST'])
@customer_login_required
def toggle_wishlist():
    cid = session['customer']['id']
    data = request.get_json(silent=True)
    vehicle_id = data.get('vehicle_id') if isinstance(data, dict) else None
    if not identifier(vehicle_id):
        return jsonify({'success': False, 'error': 'Choose a valid vehicle.'}), 400
    try:
        existing = db.table('wishlists').select('id').eq('customer_id', cid).eq('vehicle_id', vehicle_id).execute()
        if existing.data:
            removed = db.table('wishlists').delete().eq('id', existing.data[0]['id']).eq('customer_id', cid).execute()
            if removed.data:
                return jsonify({'success': True, 'action': 'removed'})
        else:
            if app.config['MARKETPLACE_ENABLED']:
                listing = public_database().table('marketplace_vehicles').select('id').eq('id', vehicle_id).limit(1).execute()
                if not listing.data:
                    legacy = db.table('vehicles').select('id').eq('id', vehicle_id).is_(
                        'shop_id', 'null').eq('status', 'available').limit(1).execute()
                    if not legacy.data:
                        return jsonify({'success': False, 'error': 'That listing is no longer available to save.'}), 404
            saved = db.table('wishlists').insert({'customer_id': cid, 'vehicle_id': vehicle_id}).execute()
            if saved.data:
                return jsonify({'success': True, 'action': 'added'})
    except Exception:
        app.logger.exception('Could not update saved vehicles')
    return jsonify({'success': False, 'error': 'Could not confirm the change. Refresh your saved vehicles before trying again.'}), 503


@app.route('/api/customer/review/submit', methods=['POST'])
@customer_login_required
def submit_review():
    cid = session['customer']['id']
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'Enter a rating and choose a completed rental.'}), 400
    booking_id, rating, comment = data.get('booking_id'), data.get('rating'), data.get('comment', '')
    if (not isinstance(booking_id, str) or not booking_id or type(rating) is not int
            or not 1 <= rating <= 5 or not isinstance(comment, str) or len(comment) > 1000):
        return jsonify({'success': False, 'error': 'Enter a rating from 1 to 5 and a comment under 1,000 characters.'}), 400
    comment = comment.strip() or None
    if comment and len(comment) < 3:
        return jsonify(success=False, error='Leave the comment blank or enter at least three characters.'), 400
    # Always use the rider's JWT so the database—not Flask—verifies the completed rental.
    if not session.get('access_token'):
        return jsonify({'success': False, 'error': 'Sign in again before submitting a review.'}), 401
    try:
        booking = db.table('bookings').select('vehicle_id').eq('id', booking_id).eq('customer_id', cid).eq('status', 'completed').execute()
        if not booking.data or not booking.data[0].get('vehicle_id'):
            return jsonify({'success': False, 'error': 'Choose one of your completed rentals.'}), 404
        existing = db.table('reviews').select('id').eq('booking_id', booking_id).eq('customer_id', cid).execute()
        if existing.data:
            return jsonify({'success': False, 'error': 'Already reviewed.'}), 409
        user_database().table('reviews').insert({'customer_id': cid, 'vehicle_id': booking.data[0]['vehicle_id'],
                                    'booking_id': booking_id, 'rating': rating, 'comment': comment}).execute()
        return jsonify({'success': True})
    except APIError as exc:
        if exc.code == '23505':
            return jsonify({'success': False, 'error': 'This booking already has a verified review.'}), 409
        app.logger.warning('Verified review could not be saved (code %s)', exc.code)
        return jsonify({'success': False, 'error': 'Review could not be verified. Please try again.'}), 503
    except Exception:
        app.logger.exception('Could not confirm review submission')
        return jsonify(success=False, error='Could not confirm your review. Refresh Your Reviews before trying again.'), 503

@app.route('/api/customer/profile/update', methods=['POST'])
@customer_login_required
def customer_update_profile_api():
    data = request.get_json(silent=True)
    limits = {'name': 100, 'phone': 32, 'city': 100}
    updates = {}
    if not isinstance(data, dict):
        return jsonify(success=False, error='Enter your profile details.'), 400
    for key, maximum in limits.items():
        value = data.get(key, '')
        if not isinstance(value, str) or len(value.strip()) > maximum:
            return jsonify(success=False, error='Check the length of your profile details.'), 400
        updates[key] = value.strip()
    if not updates['name']:
        return jsonify(success=False, error='Enter your name.'), 400
    try:
        result = db.table('customers').update(updates).eq('id', session['customer']['id']).execute()
        if result.data:
            session['customer']['name'] = updates['name']
            session.modified = True
            return jsonify(success=True)
    except Exception:
        app.logger.warning('Customer profile update could not complete')
    return jsonify(success=False, error='Could not save your profile. Please try again.'), 503

# RAZORPAY
def owned_payment_booking(booking_id):
    rows = db.table('bookings').select('id, customer_id, status, payment_status, total_amount, vehicles(*)').eq(
        'id', booking_id).eq('customer_id', session['customer']['id']).execute().data
    return rows[0] if rows else None

def payable_amount(booking):
    try:
        amount = Decimal(str(booking['total_amount']))
        if not amount.is_finite() or amount <= 0:
            return None
        return int(amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) * 100)
    except (InvalidOperation, KeyError, ValueError):
        return None

def razorpay_client():
    import razorpay
    key_id, secret = os.environ.get('RAZORPAY_KEY_ID'), os.environ.get('RAZORPAY_KEY_SECRET')
    if not key_id or not secret:
        raise RuntimeError('Razorpay credentials are not configured')
    return razorpay.Client(auth=(key_id, secret)), key_id

@app.route('/api/customer/payment/create', methods=['POST'])
@customer_login_required
def create_razorpay_order():
    data = request.get_json(silent=True)
    booking_id = data.get('booking_id') if isinstance(data, dict) else None
    if not isinstance(booking_id, str) or not booking_id:
        return jsonify({'success': False, 'error': 'Choose a booking to pay for.'}), 400
    try:
        booking = owned_payment_booking(booking_id)
        if not booking:
            return jsonify({'success': False, 'error': 'Booking not found.'}), 404
        amount = payable_amount(booking)
        if not amount or not rider_booking_state(booking)['can_pay']:
            return jsonify({'success': False, 'error': 'This booking is not payable.'}), 409
        client, key_id = razorpay_client()
        order = client.order.create({
            'amount': amount, 'currency': 'INR', 'receipt': str(booking['id']),
            'notes': {'quickrent_booking': str(booking['id']), 'quickrent_customer': str(booking['customer_id'])},
        })
        return jsonify({'success': True, 'order_id': order['id'], 'key_id': key_id,
                        'amount': amount, 'currency': 'INR'})
    except Exception:
        app.logger.exception('Could not create payment order')
        return jsonify({'success': False, 'error': 'Checkout is temporarily unavailable.'}), 503

@app.route('/api/customer/payment/verify', methods=['POST'])
@customer_login_required
def verify_razorpay_payment():
    from razorpay.errors import SignatureVerificationError
    data = request.get_json(silent=True)
    keys = ('booking_id', 'razorpay_order_id', 'razorpay_payment_id', 'razorpay_signature')
    if not isinstance(data, dict) or not all(isinstance(data.get(key), str) and data[key] for key in keys):
        return jsonify({'success': False, 'error': 'Missing payment details.'}), 400
    try:
        booking = owned_payment_booking(data['booking_id'])
        if not booking:
            return jsonify({'success': False, 'error': 'Booking not found.'}), 404
        amount = payable_amount(booking)
        state = rider_booking_state(booking)
        # Use the same approval rule as checkout. An already-paid, still-open
        # booking can reconcile the same provider payment on a safe retry.
        if not amount or (not state['can_pay'] and not (
            state['paid'] and rider_booking_state(dict(booking, payment_status='pending'))['can_pay']
        )):
            return jsonify({'success': False, 'error': 'This booking is not payable.'}), 409
        client, _ = razorpay_client()
        order_id, payment_id = data['razorpay_order_id'], data['razorpay_payment_id']
        order = client.order.fetch(order_id)
        notes = order.get('notes') or {}
        if (order.get('id') != order_id or order.get('currency') != 'INR' or order.get('amount') != amount
                or notes.get('quickrent_booking') != str(booking['id'])
                or notes.get('quickrent_customer') != str(booking['customer_id'])):
            return jsonify({'success': False, 'error': 'Payment does not match this booking.'}), 409
        client.utility.verify_payment_signature({
            'razorpay_order_id': order['id'], 'razorpay_payment_id': payment_id,
            'razorpay_signature': data['razorpay_signature'],
        })
        payment = client.payment.fetch(payment_id)
        if (payment.get('id') != payment_id or payment.get('order_id') != order_id
                or payment.get('status') != 'captured' or payment.get('currency') != 'INR'
                or payment.get('amount') != amount):
            return jsonify({'success': False, 'error': 'Payment is not confirmed. Check your booking before retrying.'}), 409

        existing = db.table('payments').select('id').eq('booking_id', booking['id']).eq(
            'customer_id', booking['customer_id']).eq('transaction_ref', payment_id).execute().data
        if not existing:
            if booking['payment_status'] == 'paid':
                return jsonify({'success': False, 'error': 'This booking is already paid.'}), 409
            db.table('payments').insert({'transaction_ref': payment_id, 'booking_id': booking['id'],
                'customer_id': booking['customer_id'], 'amount': amount / 100, 'method': 'Razorpay',
                'status': 'paid'}).execute()
        db.table('bookings').update({'payment_status': 'paid', 'payment_method': 'Razorpay'}).eq(
            'id', booking['id']).eq('customer_id', booking['customer_id']).execute()
        return jsonify({'success': True})
    except SignatureVerificationError:
        return jsonify({'success': False, 'error': 'Payment could not be verified.'}), 400
    except Exception:
        app.logger.exception('Could not confirm payment')
        return jsonify({'success': False, 'error': 'Could not confirm payment. Check the booking before paying again.'}), 503

# ══════════════════════════════════════
# ERROR HANDLERS
# ══════════════════════════════════════
@app.errorhandler(404)
def not_found(e): return render_template('404.html'), 404

@app.errorhandler(500)
def server_error(e): return render_template('505.html'), 500

if __name__ == '__main__':
    app.run(debug=True, port=5000)
