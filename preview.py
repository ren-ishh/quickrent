"""Read-only fixtures for running QuickRent locally without accounts."""
from types import SimpleNamespace
from flask import request, session, redirect, url_for, jsonify

customer = dict(id=1, user_id=1, name="Sam Patel", email="sam@example.test",
                phone="9000000000", created_at="2026-01-01")
vehicle = dict(id=1, name="Swift", brand="Maruti", year=2024, type="car",
               fuel="Petrol", transmission="Manual", seats=5, daily_rate=1500,
               status="available", registration_number="DEMO01", created_at="2026-01-01")
booking = dict(id=1, customer_id=1, vehicle_id=1, customers=customer, vehicles=vehicle,
               booking_ref="QR-DEMO", status="completed", total_amount=3540,
               start_date="2026-01-10", end_date="2026-01-12", created_at="2026-01-09")
tables = dict(customers=[customer], vehicles=[vehicle], bookings=[booking])


class PreviewTable:
    def __init__(self, name):
        self.rows = tables.get(name, [])

    def select(self, *args, **kwargs):
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, count):
        self.rows = self.rows[:count]
        return self

    def eq(self, key, value):
        self.rows = [row for row in self.rows if str(row.get(key)) == str(value)]
        return self

    def in_(self, key, values):
        self.rows = [row for row in self.rows if row.get(key) in values]
        return self

    def neq(self, key, value):
        self.rows = [row for row in self.rows if str(row.get(key)) != str(value)]
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows, count=len(self.rows))


def setup_preview(app):
    import secrets
    app.secret_key = secrets.token_hex(32)
    app.config['PREVIEW'] = True

    @app.before_request
    def preview_session():
        if request.endpoint in {'login', 'logout', 'customer_logout', 'customer_register'}:
            return redirect(url_for('role_home'))
        if request.endpoint == 'browse_published_vehicles':
            return redirect(url_for('customer_vehicles'))
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            return jsonify(success=False, error="Local preview is read-only."), 403
        if request.endpoint != 'static':
            session['customer'] = customer
            session['user'] = dict(id=2, email='staff@example.test')

    return SimpleNamespace(table=PreviewTable)
