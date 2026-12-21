-- Isolated disposable Postgres only. Do not run against any Supabase project.
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role BYPASSRLS;
CREATE SCHEMA auth;
GRANT USAGE ON SCHEMA auth TO anon, authenticated, service_role;
CREATE TABLE auth.users(id uuid PRIMARY KEY);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
$$;
CREATE TABLE public.profiles(id uuid PRIMARY KEY, customer_id text, role text NOT NULL);
CREATE TABLE public.customers(id text PRIMARY KEY);
CREATE TABLE public.payments(id text PRIMARY KEY, booking_id text, amount integer);
CREATE TABLE public.shops(
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), owner_id uuid NOT NULL UNIQUE REFERENCES public.profiles(id),
  slug text NOT NULL UNIQUE, shop_name text NOT NULL, bio text, city text NOT NULL, address text NOT NULL,
  latitude double precision NOT NULL, longitude double precision NOT NULL, created_at timestamptz DEFAULT now(),
  is_verified boolean DEFAULT false
);
CREATE TABLE public.vehicles(
  id text PRIMARY KEY, name text NOT NULL DEFAULT 'Rental vehicle', type text NOT NULL DEFAULT 'car',
  brand text, year integer, fuel text, shop_id uuid REFERENCES public.shops(id), latitude numeric, longitude numeric, status text NOT NULL DEFAULT 'available', daily_rate numeric NOT NULL DEFAULT 425.50);
CREATE TABLE public.bookings(
  id text PRIMARY KEY DEFAULT gen_random_uuid()::text, customer_id text NOT NULL, vehicle_id text NOT NULL REFERENCES public.vehicles(id), status text NOT NULL, shop_id uuid REFERENCES public.shops(id), owner_id uuid REFERENCES public.profiles(id),
  booking_ref text UNIQUE, start_date date, end_date date, total_amount numeric,
  pickup_location text, dropoff_location text, pickup_latitude numeric, pickup_longitude numeric,
  dropoff_latitude numeric, dropoff_longitude numeric, distance_km numeric,
  estimated_duration_minutes integer, payment_status text
);
CREATE TABLE public.reviews(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, booking_id text REFERENCES public.bookings(id), customer_id text NOT NULL, vehicle_id text NOT NULL, rating integer NOT NULL, comment text, shop_id uuid NOT NULL REFERENCES public.shops(id), is_hidden boolean NOT NULL DEFAULT false);
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;
CREATE POLICY legacy_profile_access ON public.profiles USING (true) WITH CHECK (true);
CREATE POLICY legacy_vehicle_access ON public.vehicles USING (true) WITH CHECK (true);
CREATE POLICY legacy_booking_access ON public.bookings USING (true) WITH CHECK (true);
CREATE POLICY legacy_review_access ON public.reviews USING (true) WITH CHECK (true);
