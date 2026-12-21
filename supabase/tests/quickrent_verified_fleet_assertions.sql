-- Local only. Run after migrating the verified fleet fixture.
SET ROLE anon;
SELECT set_config('request.jwt.claim.sub','',false);
DO $$ BEGIN
 IF (SELECT count(*) FROM public.marketplace_shops) <> 1
 OR NOT EXISTS (SELECT 1 FROM public.marketplace_shops WHERE slug='legacy-shop')
 OR (SELECT count(*) FROM public.marketplace_vehicles) <> 2
 THEN RAISE EXCEPTION 'legacy publication was not preserved'; END IF;
END $$;
RESET ROLE;
SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',false);
DO $$ BEGIN
 IF NOT EXISTS (SELECT id FROM public.bookings WHERE booking_ref='LEGACY')
 OR EXISTS (SELECT id FROM public.shop_profiles WHERE slug='private-shop')
 THEN RAISE EXCEPTION 'staff owner view is not scoped'; END IF;
 UPDATE public.shops SET shop_name='not allowed' WHERE slug='private-shop';
 IF FOUND THEN RAISE EXCEPTION 'staff owner session could change another shop'; END IF;
END $$;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
DO $$ BEGIN
 IF EXISTS (SELECT id FROM public.bookings)
 OR public.shop_set_booking_status('60000000-0000-0000-0000-000000000006','active')
 THEN RAISE EXCEPTION 'other owner access to public fleet bookings'; END IF;
END $$;
RESET ROLE;
