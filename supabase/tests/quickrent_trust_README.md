# QuickRent marketplace trust checks

These fixtures provision synthetic PostgreSQL tables and roles. Run only in a disposable local database; never run the fixture against a real project.

```sh
psql -X -v ON_ERROR_STOP=1 -f supabase/tests/quickrent_trust_fixture.sql \
  -f supabase/migrations/202612200001_quickrent_marketplace_trust.sql \
  -f supabase/migrations/202612200002_quickrent_atomic_booking.sql \
  -f supabase/migrations/202612200003_quickrent_public_catalog.sql \
  -f supabase/tests/quickrent_trust_assertions.sql
```

The test database deliberately starts with broad older policies. The checks verify store ownership, shop-only booking progression, the rider/vehicle match, rejection of self-reviews, one verified review per booking, read-only public projection, and atomic allocation at the saved price. A sequential retry is checked; staging must additionally verify with two concurrent requests.

## Staging prerequisites

- Snapshot the real schema and policies first; these migrations expect the legacy tables and fields used by Flask and the previous route-details migration. Verify default IDs, enum values, provider grants and that booking references can fit at least 15 characters. Test migration and rollback/recovery on a clone.
- Do not rely on legacy permissive RLS or user-editable profile metadata for permissions. Keep account provisioning/service privileges server-side. User-authenticated Supabase JWTs are required for owner vehicle writes, owner status RPC, verified review insertion and the atomic marketplace booking RPC. Ensure legacy booking mutations and account provisioning use an authorized server data client. Legacy inventory rows are not assigned to a shop automatically.
- Do not expose the raw reviews table as public data. Read `verified_rental_reviews`, whose public projection omits booking/customer IDs and excludes unpublished shops. Older comments are preserved, not retroactively marked verified.
- Legacy admin or other endpoints using a service role must continue to authenticate and scope their writes independently; RLS does not limit that role. Do not authorize a marketplace owner for a site-wide legacy admin route. The review trigger protects verified review updates and deletes regardless of caller.
- Recommend archived/unpublished listings rather than hard deleting vehicles. Keep financial reconciliation, concurrent provider callbacks and test-mode checkout separate from the booking-allocation test.

The existing-schema regression is a separate run with
`quickrent_existing_shops_fixture.sql`, all repository migrations in order,
then `quickrent_existing_shops_assertions.sql`. That fixture uses UUID
identifiers, pre-existing foreign keys and whole-rupee amounts. It seeds
shops and bookings **before** migration. Verify the same controls with the
actual Supabase schema and provider behavior on isolated staging before
any production rollout.

## Verified fleet and rollback

For a third run in a fresh local cluster, load both
`quickrent_existing_shops_fixture.sql` and `quickrent_verified_fleet_fixture.sql`,
then the migrations in filename order, then
`quickrent_verified_fleet_assertions.sql`. This checks the existing staff-owned
verified fleet alongside a private second shop.

For each fixture take a baseline of table columns, grants, RLS, policies
and rows. Create a savepoint before the migration statements inside one
transaction. Omit the migration files' outer transaction statements for
this check. Run the assertions, roll back to the savepoint, compare with
the baseline, reapply and repeat. Finish with ROLLBACK. For a committed
rehearsal use a private local snapshot, migrate the copy with the original
files and run the assertions. Restore the snapshot into a separate local
database and compare it with the baseline. Never target live data with
the fixtures or the restore rehearsal.

## Saved-vehicle privacy

Run these three files in a fresh disposable database, in order:
`quickrent_private_saved_vehicles_fixture.sql`,
`../migrations/20261221090600_quickrent_private_saved_vehicles.sql`, and
`quickrent_private_saved_vehicles_assertions.sql`. The fixture seeds a
saved vehicle and legacy grants. The assertions check that guests and
direct signed-in API clients cannot read or write private wishlists, that
the server can still save and remove vehicles, and that public listings
and verified reviews retain their existing access.

Production: apply only the new access-control migration through the
existing Supabase project after checking the current grants. Vercel does
not apply database migrations. Do not run the fixtures against production
or replay the earlier marketplace cutover migrations.
