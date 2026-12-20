-- Isolated disposable Postgres only. Do not run against any Supabase project.
CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role BYPASSRLS;
CREATE SCHEMA auth;
GRANT USAGE ON SCHEMA auth TO anon, authenticated, service_role;
CREATE TABLE auth.users(id uuid PRIMARY KEY, email text, email_confirmed_at timestamptz, raw_user_meta_data jsonb);
CREATE TABLE public.customers(
  id text PRIMARY KEY DEFAULT gen_random_uuid()::text, name text, email text, phone text, city text,
  total_rentals integer, total_spent numeric);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
$$;
CREATE TABLE public.profiles(id uuid PRIMARY KEY, customer_id text, role text NOT NULL);
CREATE TABLE public.vehicles(
  id text PRIMARY KEY, name text NOT NULL DEFAULT 'Rental vehicle', type text NOT NULL DEFAULT 'car',
  brand text, year integer, latitude numeric, longitude numeric, status text NOT NULL DEFAULT 'available', daily_rate numeric NOT NULL DEFAULT 425.50);
CREATE TABLE public.bookings(
  id text PRIMARY KEY DEFAULT gen_random_uuid()::text, customer_id text NOT NULL, vehicle_id text NOT NULL REFERENCES public.vehicles(id), status text NOT NULL,
  booking_ref text UNIQUE, start_date date, end_date date, total_amount numeric,
  pickup_location text, dropoff_location text, pickup_latitude numeric, pickup_longitude numeric,
  dropoff_latitude numeric, dropoff_longitude numeric, distance_km numeric,
  estimated_duration_minutes integer, payment_status text
);
CREATE TABLE public.reviews(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, booking_id text REFERENCES public.bookings(id), customer_id text NOT NULL, vehicle_id text NOT NULL, rating integer NOT NULL, comment text);
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;
CREATE POLICY legacy_profile_access ON public.profiles USING (true) WITH CHECK (true);
CREATE POLICY legacy_vehicle_access ON public.vehicles USING (true) WITH CHECK (true);
CREATE POLICY legacy_booking_access ON public.bookings USING (true) WITH CHECK (true);
CREATE POLICY legacy_review_access ON public.reviews USING (true) WITH CHECK (true);
