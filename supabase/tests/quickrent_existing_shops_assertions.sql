-- Apply to the separate existing-shops fixture database after all migrations.
-- Verify existing records, shop isolation, whole-rupee booking totals, and feedback.
SET ROLE anon;
SELECT set_config('request.jwt.claim.sub','',false);
DO $$ BEGIN
 IF EXISTS (SELECT id FROM public.marketplace_shops WHERE slug='legacy-shop')
 OR EXISTS (SELECT id FROM public.bookings)
  THEN RAISE EXCEPTION 'private shop data is visible'; END IF;
 IF has_table_privilege(current_user, 'public.customers', 'SELECT')
 OR has_table_privilege(current_user, 'public.payments', 'SELECT')
 OR has_table_privilege(current_user, 'public.vehicles', 'UPDATE')
 OR has_table_privilege(current_user, 'public.public_profiles', 'UPDATE')
  THEN RAISE EXCEPTION 'private table grants remain'; END IF;
END $$;
RESET ROLE;
SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
DO $$ BEGIN
 IF EXISTS (SELECT id FROM public.bookings WHERE booking_ref='LEGACY')
 OR EXISTS (SELECT id FROM public.vehicles)
 OR EXISTS (SELECT id FROM public.shop_profiles WHERE slug='legacy-shop')
  THEN RAISE EXCEPTION 'another owner can read existing shop data'; END IF;
 IF public.shop_set_booking_status('60000000-0000-0000-0000-000000000006','active')
  THEN RAISE EXCEPTION 'another owner changed existing booking'; END IF;
END $$;
SELECT set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',false);
DO $$ BEGIN
 IF NOT EXISTS (SELECT id FROM public.shop_profiles WHERE slug='legacy-shop' AND name='Legacy Shop')
 OR NOT EXISTS (SELECT id FROM public.bookings WHERE booking_ref='LEGACY')
  THEN RAISE EXCEPTION 'existing owner access not preserved'; END IF;
 IF NOT public.shop_set_booking_status('60000000-0000-0000-0000-000000000006','active')
 OR NOT public.shop_set_booking_status('60000000-0000-0000-0000-000000000006','completed')
  THEN RAISE EXCEPTION 'existing owner cannot progress a booking'; END IF;
END $$;
UPDATE public.shop_profiles SET name='Legacy Shop Updated', is_published=true WHERE slug='legacy-shop';
SELECT set_config('request.jwt.claim.sub','30000000-0000-0000-0000-000000000003',false);
INSERT INTO public.reviews (booking_id,customer_id,vehicle_id,rating,comment)
VALUES ('60000000-0000-0000-0000-000000000006','31000000-0000-0000-0000-000000000003','50000000-0000-0000-0000-000000000005',5,'Good service');
DO $$
DECLARE result jsonb;
BEGIN
 result := public.create_marketplace_booking('51000000-0000-0000-0000-000000000005',current_date+2,current_date+4,
 '{"pickup_location":"Station","dropoff_location":"Airport","pickup_latitude":18.5,"pickup_longitude":73.8,"dropoff_latitude":18.6,"dropoff_longitude":73.9,"distance_km":15}');
 IF (result->>'success')::boolean IS DISTINCT FROM true OR (result->>'total_amount')::numeric <> 800
  THEN RAISE EXCEPTION 'existing whole-rupee booking schema not compatible'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.shops WHERE slug='legacy-shop' AND shop_name='Legacy Shop Updated')
 OR NOT EXISTS (SELECT 1 FROM public.vehicles WHERE name='Legacy Car' AND shop_id='40000000-0000-0000-0000-000000000004')
 OR NOT EXISTS (SELECT 1 FROM public.bookings WHERE vehicle_id='51000000-0000-0000-0000-000000000005'
   AND total_amount=800 AND shop_id='40000000-0000-0000-0000-000000000004'
   AND owner_id='20000000-0000-0000-0000-000000000002')
  THEN RAISE EXCEPTION 'existing shop identity or links changed'; END IF;
END $$;
SET ROLE anon;
SELECT set_config('request.jwt.claim.sub','',false);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.verified_rental_reviews WHERE rating=5 AND comment='Good service')
 OR NOT EXISTS (SELECT id FROM public.marketplace_shops WHERE slug='legacy-shop')
  THEN RAISE EXCEPTION 'public projection did not publish verified data'; END IF;
END $$;
RESET ROLE;

-- Direct API requests must enforce the same limits as the Flask workspace.
SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub','30000000-0000-0000-0000-000000000003',false);
DO $$ BEGIN
 IF EXISTS (SELECT id FROM public.shop_profiles)
 OR public.shop_set_booking_status('60000000-0000-0000-0000-000000000006', 'active')
 THEN RAISE EXCEPTION 'rider granted shop access'; END IF;
 BEGIN
   INSERT INTO public.shop_profiles(owner_id,slug,name,city,address,latitude,longitude)
   VALUES (auth.uid(),'rider-test','Rider','Pune','Station',18.5,73.8);
   RAISE EXCEPTION 'rider created an owner profile';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
DO $$ BEGIN
 IF EXISTS (SELECT id FROM public.shop_profiles)
 OR EXISTS (SELECT 1 FROM public.shop_verified_reviews)
 OR EXISTS (SELECT 1 FROM public.bookings)
 THEN RAISE EXCEPTION 'publishing a shop exposed its workspace to another owner'; END IF;
END $$;
SELECT set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',false);
UPDATE public.shop_profiles SET is_published=false WHERE slug='legacy-shop';
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.shop_verified_reviews WHERE rating=5)
 OR EXISTS (SELECT 1 FROM public.verified_rental_reviews)
 OR has_table_privilege(current_user,'public.shop_verified_reviews','UPDATE')
 OR has_table_privilege(current_user,'public.reviews','TRUNCATE')
 THEN RAISE EXCEPTION 'private review visibility or permissions incorrect'; END IF;
 UPDATE public.reviews SET rating=1;
 IF FOUND THEN RAISE EXCEPTION 'owner altered feedback'; END IF;
END $$;
RESET ROLE;
