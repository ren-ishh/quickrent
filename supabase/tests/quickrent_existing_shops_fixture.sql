-- Synthetic production-shaped data. Run only on a disposable local database.
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role BYPASSRLS;
CREATE SCHEMA auth;
GRANT USAGE ON SCHEMA auth TO anon, authenticated, service_role;
CREATE TABLE auth.users (id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid
$$;
CREATE TABLE public.customers (id uuid PRIMARY KEY);
CREATE TABLE public.profiles (
 id uuid PRIMARY KEY REFERENCES auth.users(id), role text NOT NULL,
 customer_id uuid REFERENCES public.customers(id)
);
CREATE TABLE public.shops (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL UNIQUE REFERENCES public.profiles(id),
 shop_name text NOT NULL, slug text NOT NULL UNIQUE, bio text, address text NOT NULL, city text NOT NULL,
 latitude double precision NOT NULL, longitude double precision NOT NULL, contact_phone text, contact_email text,
 is_verified boolean NOT NULL DEFAULT false, avg_rating numeric(3,2) NOT NULL DEFAULT 0,
 review_count integer NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE public.vehicles (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL, type text NOT NULL,
 brand text, year integer, fuel text, daily_rate integer NOT NULL,
 status text DEFAULT 'available', shop_id uuid REFERENCES public.shops(id) ON DELETE CASCADE,
 owner_id uuid REFERENCES public.profiles(id), is_active boolean NOT NULL DEFAULT true
);
CREATE TABLE public.bookings (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), booking_ref text NOT NULL UNIQUE,
 customer_id uuid REFERENCES public.customers(id), vehicle_id uuid REFERENCES public.vehicles(id),
 start_date date NOT NULL, end_date date NOT NULL, total_amount integer NOT NULL,
 status text DEFAULT 'pending', payment_status text DEFAULT 'pending',
 shop_id uuid REFERENCES public.shops(id), owner_id uuid REFERENCES public.profiles(id)
);
CREATE TABLE public.reviews (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), booking_id uuid REFERENCES public.bookings(id) ON DELETE SET NULL,
 customer_id uuid NOT NULL REFERENCES public.customers(id), vehicle_id uuid NOT NULL REFERENCES public.vehicles(id),
 shop_id uuid NOT NULL REFERENCES public.shops(id) ON DELETE CASCADE, rating integer NOT NULL, comment text CHECK (char_length(trim(comment)) >= 3),
 is_hidden boolean NOT NULL DEFAULT false, UNIQUE (vehicle_id,customer_id)
);
CREATE TABLE public.payments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), booking_id uuid REFERENCES public.bookings(id),
 customer_id uuid REFERENCES public.customers(id), amount integer NOT NULL
);
CREATE VIEW public.public_profiles AS SELECT id FROM public.profiles;
GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;
CREATE POLICY legacy_bookings_select ON public.bookings FOR SELECT USING (true);
CREATE POLICY legacy_vehicle_select ON public.vehicles FOR SELECT USING (true);
ALTER TABLE public.shops ENABLE ROW LEVEL SECURITY;
CREATE POLICY shops_public_read ON public.shops FOR SELECT USING (true);

INSERT INTO auth.users VALUES
 ('10000000-0000-0000-0000-000000000001'),('20000000-0000-0000-0000-000000000002'),('30000000-0000-0000-0000-000000000003');
INSERT INTO public.customers VALUES ('31000000-0000-0000-0000-000000000003');
INSERT INTO public.profiles (id,role,customer_id) VALUES
 ('10000000-0000-0000-0000-000000000001','owner',NULL),('20000000-0000-0000-0000-000000000002','owner',NULL),
 ('30000000-0000-0000-0000-000000000003','customer','31000000-0000-0000-0000-000000000003');
INSERT INTO public.shops (id,owner_id,slug,shop_name,city,address,latitude,longitude)
VALUES ('40000000-0000-0000-0000-000000000004','20000000-0000-0000-0000-000000000002','legacy-shop','Legacy Shop','Pune','Sample street',18.5,73.8);
INSERT INTO public.vehicles (id,shop_id,owner_id,name,type,daily_rate)
VALUES
 ('50000000-0000-0000-0000-000000000005','40000000-0000-0000-0000-000000000004','20000000-0000-0000-0000-000000000002','Legacy Car','car',800),
 ('51000000-0000-0000-0000-000000000005','40000000-0000-0000-0000-000000000004','20000000-0000-0000-0000-000000000002','Spare Car','car',400);
INSERT INTO public.bookings(id,booking_ref,shop_id,owner_id,vehicle_id,customer_id,status,start_date,end_date,total_amount,payment_status)
VALUES ('60000000-0000-0000-0000-000000000006','LEGACY','40000000-0000-0000-0000-000000000004',
 '20000000-0000-0000-0000-000000000002','50000000-0000-0000-0000-000000000005','31000000-0000-0000-0000-000000000003',
 'pending',current_date+1,current_date+2,800,'paid');
INSERT INTO public.payments(booking_id,customer_id,amount)
VALUES ('60000000-0000-0000-0000-000000000006','31000000-0000-0000-0000-000000000003',800);
