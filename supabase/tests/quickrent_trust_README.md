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
