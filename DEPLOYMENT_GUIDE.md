# QuickRent owner workspace rollout

Use the existing QuickRent Supabase and Vercel projects. The homepage has Customer and Shop Owner entries. The owner button opens the authenticated workspace. Staff accounts entering through this button receive a shop session scoped to their own store. The separate staff login still requires an admin profile.

## Check Production before changing access

1. In the existing Vercel project, confirm the Production scope of `SUPABASE_URL` and `SUPABASE_KEY`. These must point to QuickRent with an anon or publishable key for public and user requests. Confirm a separate server-only `SUPABASE_SERVICE_ROLE_KEY` for the same project and a stable random `FLASK_SECRET_KEY` of at least 32 characters. Keep secret values out of logs, screenshots, version control and client code. A successful Preview build cannot confirm Production settings.
2. Keep `QUICKRENT_MARKETPLACE_ENABLED` unset or `0` on Vercel until both the application and database are ready. The flag defaults off on hosted deployments. Keep existing location search configuration. Use simulated payment providers for checks.
3. Through Supabase, check existing shops, profile roles, grants, policies, triggers, foreign keys and migration history. Confirm there are no conflicting owner or shop IDs on bookings. Check that the service role can access accounts and payment records. Confirm email/password authentication and existing test accounts. Preserve the existing IDs and foreign keys.
4. Verify a private, restorable database backup including schema, data, grants and policies. Run the [local checks](supabase/tests/quickrent_trust_README.md) and rehearse rollback. Test SQL fixtures must stay local.

## Coordinate application and database

1. Run `python -m unittest discover -s tests` and `node tests/test_booking_browser_logic.cjs`. Verify the PR head includes the latest main. Check the preview build and ensure the workspace stays off.
2. Once the server configuration is confirmed, deploy the compatible Flask code with owner access disabled. The old main uses a shared client and must not serve traffic under the new permissions. Coordinate the cutover in a maintenance window so riders do not hit a partially migrated catalog.
3. Apply missing files from [supabase/migrations](supabase/migrations) in filename order. The two 20261030 files add route and category fields. Then apply 202612200001, 202612200002 and 202612200003 in order. For an atomic release, wrap the combined statements in one transaction, omitting the individual files' outer BEGIN and COMMIT. The identity table is `public.shops`. The updatable `shop_profiles` view uses caller permissions. Previously public verified shops with an existing fleet retain visibility on first migration. Unverified shops and new shops start unpublished.
4. Verify row counts, IDs, relationships, RLS, grants and the public projections before reopening traffic. Check owner A cannot view or progress owner B's bookings, a customer cannot manage a shop, owners cannot modify verified feedback, and customer sign-in and booking still work. Owner writes and rider booking operations require the caller's Supabase JWT.
5. Enable `QUICKRENT_MARKETPLACE_ENABLED=1` in Production and redeploy the same verified revision. Match the Vercel Production deployment to the GitHub commit and domain. Using test accounts, verify both homepage links, signed-in workspace sections, owner isolation, nearby discovery, rider sign-in and booking. Stop before payment.

## Recovery

Before commit, roll back the database transaction on any failed check. After commit, disable the owner flag, redeploy the compatible version and restrict writes during recovery. Compare changes since the backup before restoring anything. Preserve new records and IDs. An app rollback cannot restore grants, and the previous shared-client code is incompatible with the restricted tables.
