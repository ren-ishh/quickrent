DO $$
DECLARE role_name text;
BEGIN
  FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF has_table_privilege(role_name, 'public.wishlists', 'SELECT, INSERT, UPDATE, DELETE') OR
       has_table_privilege(role_name, 'public.wishlist', 'SELECT, INSERT, UPDATE, DELETE') OR
       has_table_privilege(role_name, 'public.public_profiles', 'SELECT') OR
       has_table_privilege(role_name, 'public.vehicle_ratings', 'SELECT') OR
       has_function_privilege(role_name, 'public.quickrent_verify_rental_review()', 'EXECUTE')
    THEN RAISE EXCEPTION 'Private objects remain accessible to %', role_name; END IF;
    IF NOT has_table_privilege(role_name, 'public.marketplace_shops', 'SELECT') OR
       NOT has_table_privilege(role_name, 'public.verified_rental_reviews', 'SELECT')
    THEN RAISE EXCEPTION 'Public catalog or reviews are no longer readable by %', role_name; END IF;
  END LOOP;
  IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.wishlists'::regclass) OR
     NOT has_table_privilege('service_role', 'public.wishlists', 'SELECT') OR
     NOT has_table_privilege('service_role', 'public.wishlists', 'INSERT') OR
     NOT has_table_privilege('service_role', 'public.wishlists', 'DELETE') OR
     (SELECT count(*) FROM public.wishlists) <> 1 OR
     has_function_privilege('anon', 'public.admin_user_stats()', 'EXECUTE') OR
     NOT has_function_privilege('authenticated', 'public.admin_user_stats()', 'EXECUTE')
  THEN RAISE EXCEPTION 'Wishlist, retained data, or administrative grants are incorrect'; END IF;
END $$;
SET ROLE service_role;
INSERT INTO public.wishlists VALUES ('service-row');
DELETE FROM public.wishlists WHERE id = 'service-row';
RESET ROLE;
SET ROLE authenticated;
INSERT INTO public.reviews VALUES ('review-trigger-still-fires');
RESET ROLE;
