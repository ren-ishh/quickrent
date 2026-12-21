BEGIN;

-- QuickRent accesses account wishlists through its server after checking the
-- signed-in customer's ID. These legacy tables are not public API resources.
DO $$
DECLARE name text;
BEGIN
  FOREACH name IN ARRAY ARRAY['wishlists', 'wishlist'] LOOP
    IF to_regclass('public.' || name) IS NOT NULL THEN
      EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', name);
      EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC, anon, authenticated', name);
      EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO service_role', name);
    END IF;
  END LOOP;
END $$;

-- The live app uses narrow marketplace projections, not these older views.
-- Preserve internal access and keep the supported marketplace views untouched.
DO $$
DECLARE name text;
BEGIN
  FOREACH name IN ARRAY ARRAY['public_profiles', 'vehicle_ratings'] LOOP
    IF to_regclass('public.' || name) IS NOT NULL THEN
      EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC, anon, authenticated', name);
    END IF;
  END LOOP;
END $$;

-- Admin routines retain their existing authenticated role checks. Trigger
-- routines continue firing normally but are not part of the HTTP API.
DO $$
DECLARE routine text;
BEGIN
  FOREACH routine IN ARRAY ARRAY['admin_user_stats()', 'admin_set_review_hidden(uuid,boolean)'] LOOP
    IF to_regprocedure('public.' || routine) IS NOT NULL THEN
      EXECUTE 'REVOKE EXECUTE ON FUNCTION public.' || routine || ' FROM PUBLIC, anon';
    END IF;
  END LOOP;
  FOREACH routine IN ARRAY ARRAY['quickrent_verify_rental_review()', 'recalculate_ratings()', 'reviews_before_write()'] LOOP
    IF to_regprocedure('public.' || routine) IS NOT NULL THEN
      EXECUTE 'REVOKE EXECUTE ON FUNCTION public.' || routine || ' FROM PUBLIC, anon, authenticated';
    END IF;
  END LOOP;
END $$;

COMMIT;
