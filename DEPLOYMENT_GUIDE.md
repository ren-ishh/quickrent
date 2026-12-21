# Deploy QuickRent on Vercel

QuickRent uses Flask and Supabase. The main page at `/` opens the existing three role pages. Customers can browse registered shops at `/customer/explore` and their vehicles without creating an account. Booking requires a verified customer. Shop management and staff access require separate sign-in.

## Prepare the database

1. Back up the existing database and check the migrations on a staging copy. These migrations extend QuickRent's existing tables. They change row-level access for customers, profiles, vehicles, bookings and reviews. Verify the legacy column types, defaults, grants and existing Auth triggers on the copy first. In particular, a signup trigger must not assign every new shop owner a customer profile.
2. Check whether the two existing `20261030` scripts in [supabase/migrations](supabase/migrations) have been applied. Run any missing scripts for booking routes and vehicle categories first. They share a date prefix, so use the full filenames when running SQL.
3. Apply the four new scripts once in this order, using a privileged migration connection.

   - [Shop ownership, bookings and verified reviews](supabase/migrations/202612200001_quickrent_marketplace_trust.sql)
   - [Atomic rental allocation](supabase/migrations/202612200002_quickrent_atomic_booking.sql)
   - [Public catalog and cancellation](supabase/migrations/202612200003_quickrent_public_catalog.sql)
   - [Verified customer setup](supabase/migrations/202612200004_quickrent_rider_account.sql)

4. Check that Supabase exposes the new views and functions to the intended roles. The [database checks](supabase/tests/quickrent_trust_README.md) use a disposable local database. Never run their fixture or assertions in the project.

Keep the previous deployment available until the checks pass. An application rollback alone cannot undo the database permissions. Plan database recovery from the snapshot before release.

## Configure Auth and Vercel

- Enable Supabase email sign-in and new signups. Set the Auth site URL to the deployed origin and allow the intended confirmation redirects. Configure SMTP for delivery to real customers. Include the one-time code `{{ .Token }}` in the **Magic Link** and **Confirm signup** email templates. Keep `{{ .ConfirmationURL }}` in the confirmation template for shop owners and existing password signup. The customer form accepts 6–10 digits for ten minutes, subject to the provider's expiry and rate limits.
- Set the Vercel project's server environment using [.env.example](.env.example). Use the project URL, an anonymous or publishable key for `SUPABASE_KEY`, and a separate server-only `SUPABASE_SERVICE_ROLE_KEY` for staff and account operations. Generate a unique `FLASK_SECRET_KEY` with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Never commit these values. Use a separate staging project for previews.
- Keep `QUICKRENT_MARKETPLACE_ENABLED=1` for the shop flow. Setting it to `0` disables registered storefronts, store management and new bookings. Public local search remains available. This flag does not undo migrations.
- Configure the Razorpay key pair for checkout and the optional SendGrid credentials for app emails. Supabase handles the email codes. Check payment creation, verification and reconciliation in Razorpay sandbox before enabling live charges.
- Import this repository into Vercel as a Flask project with the project root at the repository root. Deploy after configuration and database checks. Confirm the intended commit and domain in Vercel.

## Verify before release

1. Register a shop at `/shop/register`. Confirm the email, sign in at `/login`, add a vehicle in the shop dashboard, then enable **Show this storefront publicly** in shop settings. A shop's public address and coordinates are visible to guests. Existing vehicles with no shop stay unlisted. Associate them only after confirming ownership.
2. Open Explore as a guest. Try a registered city, a neighborhood, and **Use my location** on HTTPS. Explore requests location permission unless a search area is already selected. A user can decline and search manually. Search text may be sent to Photon or Open-Meteo for area suggestions and geocoding. Nearby search covers 20 km. OpenStreetMap provides map tiles and rental listings via Photon and Overpass. For additional rental listings around Law Gate, see [directory sources](static/data/SOURCES.md). Setting the server-only `GOOGLE_MAPS_API_KEY` makes Places API (New) Text Search the primary listing provider. Restrict the key, set quotas, and review billing for contact details, opening hours and ratings before enabling it. All shops have directions. Only registered, published QuickRent shops have a booking link.
3. Open a vehicle and continue with an email code. Select dates and pickup and return points. Confirm that a pending request appears for both the customer and the correct shop. Check that an unrelated owner cannot see it. Try two simultaneous requests for one vehicle. Only one open rental is allowed, even for different dates. The database calculates the price.
4. Verify cancellation or decline releases the vehicle. Verify approval enables checkout, then complete a rental and check that the customer can submit one verified review. Unpublish the storefront and confirm both Explore and direct booking exclude it.

## Local checks

Install `requirements.txt` in a virtual environment and run the following from the repository root.

```sh
python -m unittest discover -s tests -v
node tests/test_booking_browser_logic.cjs
```
