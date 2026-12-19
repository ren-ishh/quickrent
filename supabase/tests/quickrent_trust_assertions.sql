INSERT INTO auth.users VALUES ('10000000-0000-0000-0000-000000000001'), ('20000000-0000-0000-0000-000000000002'), ('30000000-0000-0000-0000-000000000003');
INSERT INTO public.profiles VALUES ('10000000-0000-0000-0000-000000000001','owner-rider','customer'), ('20000000-0000-0000-0000-000000000002','rider','customer'), ('30000000-0000-0000-0000-000000000003','other','customer');
SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
INSERT INTO public.shop_profiles(owner_id,slug,name,city,address,latitude,longitude,is_published)
VALUES (auth.uid(),'demo-garage','Demo Garage','Pune','Test address',18.52,73.85,true);
INSERT INTO public.vehicles(id,shop_id) SELECT vehicle.id, shop.id FROM public.shop_profiles shop CROSS JOIN (VALUES ('v1'), ('v2')) vehicle(id) WHERE slug='demo-garage';
RESET ROLE;
INSERT INTO public.bookings(id,customer_id,vehicle_id,status) VALUES ('b1','rider','v1','pending'), ('self','owner-rider','v1','completed');
SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub','30000000-0000-0000-0000-000000000003',false);
DO $$ BEGIN
 IF public.shop_set_booking_status('b1','active') OR EXISTS (SELECT 1 FROM public.bookings) THEN RAISE EXCEPTION 'other user access'; END IF;
END $$;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
DO $$ BEGIN
 IF public.shop_set_booking_status('b1','completed') THEN RAISE EXCEPTION 'completion skipped acceptance'; END IF;
 IF NOT public.shop_set_booking_status('b1','active') OR NOT public.shop_set_booking_status('b1','completed') THEN RAISE EXCEPTION 'owner could not progress booking'; END IF;
 BEGIN
  INSERT INTO public.reviews(booking_id,customer_id,vehicle_id,rating,comment) VALUES ('self','owner-rider','v1',5,'test');
  RAISE EXCEPTION 'shop owner can review their own storefront';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
SELECT set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',false);
INSERT INTO public.reviews(booking_id,customer_id,vehicle_id,rating,comment) VALUES ('b1','rider','v1',5,'Great rental');
DO $$ BEGIN
 BEGIN
  INSERT INTO public.reviews(booking_id,customer_id,vehicle_id,rating,comment) VALUES ('b1','rider','v1',1,'Duplicate');
  RAISE EXCEPTION 'duplicate review accepted';
 EXCEPTION WHEN unique_violation THEN NULL; END;
END $$;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
UPDATE public.reviews SET rating=1;
DELETE FROM public.reviews;
RESET ROLE;
SELECT set_config('request.jwt.claim.sub','',false);
SET ROLE anon;
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM public.vehicles) THEN RAISE EXCEPTION 'raw inventory is public'; END IF;
 IF EXISTS (SELECT 1 FROM public.reviews) THEN RAISE EXCEPTION 'private reviews table exposed'; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.verified_rental_reviews WHERE vehicle_id='v1' AND rating=5 AND comment='Great rental') THEN RAISE EXCEPTION 'verified review missing or altered'; END IF;
END $$;
RESET ROLE;

SELECT set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',false);
SET ROLE authenticated;
DO $$
DECLARE
 route jsonb := '{"pickup_location":"Station","dropoff_location":"Airport","pickup_latitude":18.5,"pickup_longitude":73.8,"dropoff_latitude":18.6,"dropoff_longitude":73.9,"distance_km":15,"estimated_duration_minutes":30}';
 first jsonb;
 second jsonb;
BEGIN
 first := public.create_marketplace_booking('v2',current_date+2,current_date+4,route);
 second := public.create_marketplace_booking('v2',current_date+2,current_date+4,route);
 IF (first->>'success')::boolean IS DISTINCT FROM true OR (first->>'total_amount')::numeric <> 851.00
    OR (second->>'success')::boolean IS DISTINCT FROM false THEN
   RAISE EXCEPTION 'booking allocation or trusted amount incorrect: %, %', first, second;
 END IF;
END $$;
RESET ROLE;
DO $$ BEGIN
 IF (SELECT count(*) FROM public.bookings WHERE vehicle_id='v2') <> 1 OR
    NOT EXISTS (SELECT 1 FROM public.vehicles WHERE id='v2' AND status='rented') THEN
   RAISE EXCEPTION 'booking transaction did not update both tables exactly once';
 END IF;
END $$;

SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
SET ROLE authenticated;
DO $$
DECLARE ref text;
BEGIN
 SELECT b.id INTO ref FROM public.bookings b WHERE b.vehicle_id='v2';
 IF NOT public.shop_set_booking_status(ref,'cancelled') THEN RAISE EXCEPTION 'owner decline failed'; END IF;
 IF public.shop_set_booking_status(ref,'active') THEN RAISE EXCEPTION 'declined booking reactivated'; END IF;
 IF NOT EXISTS (SELECT 1 FROM public.vehicles WHERE id='v2' AND status='available') THEN RAISE EXCEPTION 'inventory did not release'; END IF;
END $$;
RESET ROLE;


-- Public catalog selects only published vehicles and projects aggregate feedback.
SELECT set_config('request.jwt.claim.sub','',false);
SET ROLE anon;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.marketplace_vehicles WHERE id='v1') OR
    NOT EXISTS (SELECT 1 FROM public.marketplace_vehicle_ratings WHERE vehicle_id='v1' AND rating_count=1 AND rating_avg=5) OR
    NOT EXISTS (SELECT 1 FROM public.marketplace_shop_ratings WHERE rating_count=1 AND rating_avg=5) THEN
   RAISE EXCEPTION 'public catalog or verified rating aggregate missing';
 END IF;
END $$;
RESET ROLE;
UPDATE public.shop_profiles SET is_published=false WHERE slug='demo-garage';
SET ROLE anon;
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM public.marketplace_vehicles) OR EXISTS (SELECT 1 FROM public.marketplace_shop_ratings) THEN
   RAISE EXCEPTION 'unpublished public data disclosed';
 END IF;
END $$;
RESET ROLE;
UPDATE public.shop_profiles SET is_published=true WHERE slug='demo-garage';
INSERT INTO public.bookings(id,customer_id,vehicle_id,status,payment_status)
VALUES ('rider-cancels','rider','v2','pending','pending');
UPDATE public.vehicles SET status='rented' WHERE id='v2';
SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub','10000000-0000-0000-0000-000000000001',false);
DO $$ BEGIN
 IF public.cancel_marketplace_booking('rider-cancels') THEN RAISE EXCEPTION 'unrelated rider cancellation'; END IF;
 BEGIN
  UPDATE public.vehicles SET status='available' WHERE id='v2';
  RAISE EXCEPTION 'owner changed an allocated vehicle state';
 EXCEPTION WHEN check_violation THEN NULL; END;
END $$;
SELECT set_config('request.jwt.claim.sub','20000000-0000-0000-0000-000000000002',false);
DO $$ BEGIN
 IF NOT public.cancel_marketplace_booking('rider-cancels') THEN RAISE EXCEPTION 'rider cancellation failed'; END IF;
 IF public.cancel_marketplace_booking('rider-cancels') THEN RAISE EXCEPTION 'rider cancellation replay succeeded'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.vehicles WHERE id='v2' AND status='available') THEN
  RAISE EXCEPTION 'rider cancellation did not release vehicle';
 END IF;
END $$;
