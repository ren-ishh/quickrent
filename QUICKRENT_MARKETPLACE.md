# QuickRent marketplace: staging and verification

This branch adds a public catalog and two customer-facing account types. Existing staff administration is separate; registering a storefront does not grant staff privileges.

- Riders can browse published shops and available vehicles, filter by city, category, keywords and daily budget, sort by price or verified rating, see verified reviews on each listing and storefront, and opt into approximate-distance sorting. Distance in discovery is straight-line, not a travel time; the selected listing opens its booking sheet. Riders can choose map points or enter coordinates manually. Distance is calculated locally unless the rider asks OSRM for a driving estimate; nearby shop lookup is also opt-in.
- Riders can save a short list locally or share a vehicle/storefront URL. The short list is per-browser, not synced, and does not keep search location or checkout data. The rider’s Saved Vehicles page shows it separately from account saves.
- Shop owners confirm their email, sign in, then edit and publish a storefront. They can add vehicles and respond to pending requests. Owners cannot create, edit or delete verified feedback about their shop. A verified review matches a completed booking; it is not a background check on the shop.
- The single Shop Owner workspace groups fleet and rental activity, vehicle and storefront editors, payment status, and read-only verified reviews. Payment figures summarize recent paid bookings, not shop payouts. The signed-in shop owner does not inherit legacy staff permissions.
- Marketplace booking creation locks the vehicle and persists server pricing, availability and the request in one database operation. It reserves one open rental per vehicle, not a future date-based availability calendar. Riders can cancel unpaid pending requests; paid changes need support, not a promised automatic refund.
- The web app supplies a root-scoped service worker and manifest. It caches only a generic offline shell. Sign-in, location requests, booking, reviews and payments require a connection. Install via the browser's app option or Add to Home Screen where supported.

## Before any hosted rollout

1. Snapshot or clone the actual Supabase schema into a disposable environment. The repository does not contain the original schema. The workspace reuses the existing shops table and preserves its IDs and foreign keys. Validate the schema, grants, policies, and existing triggers before applying the migrations. Existing shops stay off the new public catalog until published by their owner. See [the database checks](supabase/tests/quickrent_trust_README.md). Keep unassigned legacy vehicles unchanged until their ownership is confirmed.
2. Set a unique FLASK_SECRET_KEY (32+ characters), an anon/publishable SUPABASE_KEY, and server-only SUPABASE_SERVICE_ROLE_KEY for trusted provisioning, legacy admin and verified payment writes. Set the correct Supabase email redirect base URL. Existing sessions without a recorded expiry must sign in again.
3. Hosted preview activation is off by default. The existing QuickRent production deployment enables the workspace after its schema cutover; its build checks the owner schema and server access before promotion. Keep other hosted environments off until they have their own schema and credentials. Check storefront ownership, allocation, cancellation and completed-rental reviews with separate test accounts.
4. Verify Razorpay in test mode against staged orders and the existing payment table; reconcile previous open orders before allowing retries. Concurrent provider callbacks and refunds are separate work. Do not send emails or test payments with production credentials.
5. On physical Android and iOS, test home-screen installation, geolocation permission, accessibility and booking sheets before production. A staging preview is not a production release.

## Release hold points

- Validate against an isolated schema copy, including legacy review triggers, real provider sign-in and a separate owner per shop. Local tests use synthetic rows only.
- Reconcile the draft against current main and verify the homepage, nearby discovery and customer flows still work.
- Before touching production database permissions, verify the server-only credentials, rehearse the rollback and deployment order, and confirm the current live app's access won't break. Never point a Preview deployment at production for this test.

## Local checks

Run python -m unittest discover -s tests -v and npm ci followed by npm run build:assets. The Python tests use fake providers. A disposable PostgreSQL 17.9 instance passed the SQL policy checks and a two-connection booking race: the second rider waited on the vehicle lock and could not book the same vehicle. Never apply the synthetic database fixture to a real Supabase project. Repeat the same race on a staging clone with the real schema before rollout.

## Production migration record

The original QuickRent project applied the five SQL files in `supabase/migrations` in one transaction, recorded in Supabase as `quickrent_owner_workspace_atomic_cutover`. Do not reapply those files to that project as new migrations.
