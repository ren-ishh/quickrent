"""Public, bounded vehicle comparison using current catalog prices only."""
from decimal import Decimal, InvalidOperation
from flask import request, render_template


def register_comparison(app, public_database):
    # Import after marketplace.py has initialized; keeps the standalone feature
    # separate from account and shop-owner write routes.
    from marketplace import identifier, SHOP_FIELDS, PUBLIC_VEHICLE_FIELDS

    @app.get('/compare')
    def compare_vehicles():
        raw_ids = request.args.getlist('vehicle')
        ids = list(dict.fromkeys(raw_ids))
        raw_days = request.args.get('days', '1')
        valid_days = raw_days.isascii() and raw_days.isdigit() and len(raw_days) <= 3
        days = int(raw_days) if valid_days else 0
        ctx = dict(vehicles=[], selected_ids=ids, days=days if 1 <= days <= 90 else 1,
                   omitted=0, lowest=None)
        if not app.config['MARKETPLACE_ENABLED']:
            return render_template('marketplace/compare.html', **ctx,
                                   error='Vehicle comparison is not available yet.'), 503
        if len(raw_ids) > 3 or not all(identifier(v) for v in ids) or not 1 <= days <= 90:
            return render_template('marketplace/compare.html', **dict(ctx, selected_ids=[]),
                                   error='Choose up to three vehicles and a rental length of 1–90 days.'), 400
        if not ids:
            return render_template('marketplace/compare.html', **ctx)
        try:
            db = public_database()
            rows = db.table('marketplace_vehicles').select(PUBLIC_VEHICLE_FIELDS).in_(
                'id', ids).limit(3).execute().data or []
            shop_ids = list({str(row['shop_id']) for row in rows if row.get('shop_id') is not None})
            shops = (db.table('marketplace_shops').select(SHOP_FIELDS).eq('is_published', True).in_(
                'id', shop_ids).limit(3).execute().data or []) if shop_ids else []
            shop_by_id = {str(row['id']): row for row in shops}
            rows = [row for row in rows if str(row.get('shop_id')) in shop_by_id]
            # One batched aggregate query; no per-vehicle reviews or personal data.
            ratings = (db.table('marketplace_vehicle_ratings').select(
                'vehicle_id,rating_avg,rating_count').in_(
                'vehicle_id', [row['id'] for row in rows]).limit(3).execute().data or []) if rows else []
            rating_by_id = {str(row['vehicle_id']): row for row in ratings}
            by_id = {str(row['id']): row for row in rows}
            vehicles = []
            for vehicle_id in ids:
                if vehicle_id not in by_id:
                    continue
                row = dict(by_id[vehicle_id])
                row['shop'] = shop_by_id[str(row['shop_id'])]
                rating = rating_by_id.get(vehicle_id, {})
                row['rating_avg'] = rating.get('rating_avg')
                row['rating_count'] = rating.get('rating_count', 0)
                try:
                    rate = Decimal(str(row['daily_rate']))
                    row['estimate'] = rate * days if rate.is_finite() and rate > 0 else None
                except (KeyError, InvalidOperation, TypeError, ValueError):
                    row['estimate'] = None
                vehicles.append(row)
            current = [v['estimate'] for v in vehicles if v['status'] == 'available' and v['estimate'] is not None]
            ctx.update(vehicles=vehicles, omitted=len(ids)-len(vehicles),
                       lowest=min(current) if len(current) >= 2 else None)
            return render_template('marketplace/compare.html', **ctx)
        except Exception:
            app.logger.exception('Could not load public comparison')
            return render_template('marketplace/compare.html', **ctx,
                                   error='Comparison is temporarily unavailable. Try again without changing your selection.'), 503
