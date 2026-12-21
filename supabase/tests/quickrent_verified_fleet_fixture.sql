-- Local only, after quickrent_existing_shops_fixture.sql and before migration.
-- Match production's staff-owned verified fleet plus an unverified second shop.
UPDATE public.profiles SET role='admin' WHERE id='20000000-0000-0000-0000-000000000002';
UPDATE public.shops SET is_verified=true WHERE slug='legacy-shop';
INSERT INTO public.shops (owner_id,slug,shop_name,city,address,latitude,longitude)
VALUES ('10000000-0000-0000-0000-000000000001','private-shop','Second Shop','Pune','Street',18.5,73.8);
CREATE POLICY legacy_staff_can_edit_shops ON public.shops FOR UPDATE USING (true) WITH CHECK (true);
