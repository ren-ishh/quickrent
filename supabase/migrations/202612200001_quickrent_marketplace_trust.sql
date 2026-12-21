BEGIN;

-- Reuse the existing storefront and all its foreign keys. The compatibility
-- view only maps field names; it inherits the caller's grants and row policies.
-- Preserve the verified fleet that the old directory already made public.
-- Never turn a previously saved publication choice back on.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
                 AND table_name='shops' AND column_name='is_published') THEN
    ALTER TABLE public.shops ADD COLUMN is_published boolean NOT NULL DEFAULT false;
    IF EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='shops'
               AND policyname='shops_public_read' AND cmd='SELECT' AND qual='true'
               AND roles && ARRAY['public','anon']::name[])
       AND has_table_privilege('anon','public.shops','SELECT') THEN
      UPDATE public.shops s SET is_published=true
      WHERE s.is_verified AND EXISTS (SELECT 1 FROM public.vehicles v WHERE v.shop_id=s.id);
    END IF;
  END IF;
END $$;
ALTER TABLE public.vehicles ADD COLUMN IF NOT EXISTS description text NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS quickrent_vehicles_shop_idx ON public.vehicles(shop_id);
ALTER TABLE public.reviews ADD COLUMN IF NOT EXISTS rental_verified_at timestamptz;
CREATE UNIQUE INDEX quickrent_one_verified_review_per_booking
  ON public.reviews(booking_id) WHERE rental_verified_at IS NOT NULL;

-- RLS cannot prevent TRUNCATE. Older Supabase default grants can include it.
REVOKE TRUNCATE, REFERENCES, TRIGGER ON public.vehicles, public.profiles,
  public.bookings, public.reviews FROM PUBLIC, anon, authenticated;
DO $$ BEGIN
  IF to_regclass('public.public_profiles') IS NOT NULL THEN
    REVOKE INSERT, UPDATE, DELETE ON public.public_profiles FROM PUBLIC, anon, authenticated;
  END IF;
END $$;

-- Auth metadata is not an entitlement. Only server-provisioned shop owners
-- and existing staff acting on their own shop may manage it.
CREATE FUNCTION public.quickrent_is_shop_manager() RETURNS boolean
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = '' AS $$
  SELECT EXISTS (SELECT 1 FROM public.profiles
    WHERE id = (SELECT auth.uid()) AND role IN ('owner','admin'))
$$;
REVOKE ALL ON FUNCTION public.quickrent_is_shop_manager() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.quickrent_is_shop_manager() TO authenticated, service_role;
ALTER TABLE public.shops ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.shops FROM PUBLIC, anon, authenticated;
GRANT SELECT (id, owner_id, slug, shop_name, bio, city, address, latitude, longitude, created_at, is_published)
  ON public.shops TO authenticated;
GRANT INSERT (owner_id, slug, shop_name, bio, city, address, latitude, longitude, is_published)
  ON public.shops TO authenticated;
GRANT UPDATE (slug, shop_name, bio, city, address, latitude, longitude, is_published)
  ON public.shops TO authenticated;
CREATE POLICY quickrent_shop_read_guard ON public.shops AS RESTRICTIVE FOR SELECT TO authenticated
  USING (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()));
CREATE POLICY quickrent_shop_read ON public.shops FOR SELECT TO authenticated
  USING (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()));
CREATE POLICY quickrent_shop_create_guard ON public.shops AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()));
CREATE POLICY quickrent_shop_create ON public.shops FOR INSERT TO authenticated
  WITH CHECK (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()));
CREATE POLICY quickrent_shop_edit_guard ON public.shops AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()))
  WITH CHECK (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()));
CREATE POLICY quickrent_shop_edit ON public.shops FOR UPDATE TO authenticated
  USING (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()))
  WITH CHECK (owner_id = (SELECT auth.uid()) AND (SELECT public.quickrent_is_shop_manager()));

CREATE VIEW public.shop_profiles WITH (security_invoker=true, security_barrier=true) AS
 SELECT id, owner_id, slug, shop_name AS name, bio AS description, city, address,
        latitude, longitude, created_at, is_published FROM public.shops;
REVOKE ALL ON public.shop_profiles FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.shop_profiles TO authenticated, service_role;

-- Guests never query the editable owner view or receive owner identities.
CREATE VIEW public.marketplace_shops WITH (security_barrier=true) AS
 SELECT id, slug, shop_name AS name, bio AS description, city, address,
        latitude, longitude, created_at, is_published
 FROM public.shops WHERE is_published;
REVOKE ALL ON public.marketplace_shops FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.marketplace_shops TO anon, authenticated, service_role;

-- Guards are restrictive so older permissive policies cannot widen shop ownership.
ALTER TABLE public.vehicles ENABLE ROW LEVEL SECURITY;
REVOKE INSERT, UPDATE, DELETE ON public.vehicles FROM PUBLIC, anon, authenticated;
GRANT INSERT (id, shop_id, name, type, brand, year, fuel, daily_rate, latitude, longitude, description, status)
  ON public.vehicles TO authenticated;
GRANT UPDATE (name, type, brand, year, fuel, daily_rate, latitude, longitude, description, status)
  ON public.vehicles TO authenticated;
CREATE POLICY quickrent_vehicle_no_anonymous ON public.vehicles AS RESTRICTIVE FOR SELECT TO anon USING (false);
CREATE POLICY quickrent_vehicle_visible ON public.vehicles AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT auth.uid()) IS NOT NULL AND
    (shop_id IS NULL OR EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id)));
CREATE POLICY quickrent_vehicle_public_read ON public.vehicles FOR SELECT TO authenticated
  USING (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id));
CREATE POLICY quickrent_vehicle_insert_guard ON public.vehicles AS RESTRICTIVE FOR INSERT TO anon, authenticated
  WITH CHECK (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id AND s.owner_id = (SELECT auth.uid())));
CREATE POLICY quickrent_vehicle_insert_owner ON public.vehicles FOR INSERT TO authenticated
  WITH CHECK (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id AND s.owner_id = (SELECT auth.uid())));
CREATE POLICY quickrent_vehicle_update_guard ON public.vehicles AS RESTRICTIVE FOR UPDATE TO anon, authenticated
  USING (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id AND s.owner_id = (SELECT auth.uid())))
  WITH CHECK (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id AND s.owner_id = (SELECT auth.uid())));
CREATE POLICY quickrent_vehicle_update_owner ON public.vehicles FOR UPDATE TO authenticated
  USING (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id AND s.owner_id = (SELECT auth.uid())))
  WITH CHECK (EXISTS (SELECT 1 FROM public.shops s WHERE s.id = vehicles.shop_id AND s.owner_id = (SELECT auth.uid())));
CREATE POLICY quickrent_vehicle_delete_guard ON public.vehicles AS RESTRICTIVE FOR DELETE TO anon, authenticated
  USING (false);

-- Keep the verified review attached to the original shop even if a vendor later
-- attempts to transfer the vehicle to another storefront that they own.
CREATE FUNCTION public.quickrent_no_shop_reassignment() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
  IF OLD.shop_id IS NOT NULL AND OLD.shop_id IS DISTINCT FROM NEW.shop_id THEN
    RAISE EXCEPTION 'A listed vehicle cannot change storefront' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER quickrent_vehicle_shop_fixed BEFORE UPDATE OF shop_id ON public.vehicles
  FOR EACH ROW EXECUTE FUNCTION public.quickrent_no_shop_reassignment();

-- Do not trust account ownership data a renter can rewrite themselves.
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
CREATE POLICY quickrent_profiles_read_guard ON public.profiles AS RESTRICTIVE FOR SELECT TO anon, authenticated
  USING (id = (SELECT auth.uid()));
CREATE POLICY quickrent_profiles_self_read ON public.profiles FOR SELECT TO authenticated
  USING (id = (SELECT auth.uid()));
CREATE POLICY quickrent_profiles_insert_guard ON public.profiles AS RESTRICTIVE FOR INSERT TO anon, authenticated
  WITH CHECK (false);
CREATE POLICY quickrent_profiles_update_guard ON public.profiles AS RESTRICTIVE FOR UPDATE TO anon, authenticated
  USING (false) WITH CHECK (false);
CREATE POLICY quickrent_profiles_delete_guard ON public.profiles AS RESTRICTIVE FOR DELETE TO anon, authenticated
  USING (false);

-- Resolve the current renter through the existing account mapping. This helper
-- accepts no caller-selected identity and returns only the caller's own row ID.
CREATE FUNCTION public.quickrent_current_customer() RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
  SELECT p.customer_id::text FROM public.profiles p
  WHERE p.id = (SELECT auth.uid()) AND p.role = 'customer'
$$;
REVOKE ALL ON FUNCTION public.quickrent_current_customer() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.quickrent_current_customer() TO anon, authenticated, service_role;

-- The browser must not be able to read or write customer records or payment
-- amounts directly. Legacy Flask staff operations use the server-side client.
ALTER TABLE public.customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.customers, public.payments FROM PUBLIC, anon, authenticated;

ALTER TABLE public.bookings ENABLE ROW LEVEL SECURITY;
CREATE POLICY quickrent_booking_no_anonymous ON public.bookings AS RESTRICTIVE FOR SELECT TO anon USING (false);
CREATE POLICY quickrent_booking_read_guard ON public.bookings AS RESTRICTIVE FOR SELECT TO authenticated
  USING (customer_id::text = (SELECT public.quickrent_current_customer()) OR EXISTS (
    SELECT 1 FROM public.vehicles v JOIN public.shops s ON s.id = v.shop_id
    WHERE v.id = bookings.vehicle_id AND s.owner_id = (SELECT auth.uid())
      AND (bookings.shop_id IS NULL OR bookings.shop_id = s.id)
      AND (bookings.owner_id IS NULL OR bookings.owner_id = s.owner_id)));
CREATE POLICY quickrent_booking_rider_read ON public.bookings FOR SELECT TO authenticated
  USING (customer_id::text = (SELECT public.quickrent_current_customer()));
CREATE POLICY quickrent_booking_owner_read ON public.bookings FOR SELECT TO authenticated
  USING (EXISTS (
    SELECT 1 FROM public.vehicles v JOIN public.shops s ON s.id = v.shop_id
    WHERE v.id = bookings.vehicle_id AND s.owner_id = (SELECT auth.uid())
      AND (bookings.shop_id IS NULL OR bookings.shop_id = s.id)
      AND (bookings.owner_id IS NULL OR bookings.owner_id = s.owner_id)));

-- Existing renter mutation policies (if any) cannot be used to create a
-- completed booking or alter the identity/status of a booking used as proof.
-- Route all booking writes through the server's authorized service client.
CREATE POLICY quickrent_booking_insert_guard ON public.bookings AS RESTRICTIVE FOR INSERT TO anon, authenticated
  WITH CHECK (false);
CREATE POLICY quickrent_booking_update_guard ON public.bookings AS RESTRICTIVE FOR UPDATE TO anon, authenticated
  USING (false) WITH CHECK (false);
CREATE POLICY quickrent_booking_delete_guard ON public.bookings AS RESTRICTIVE FOR DELETE TO anon, authenticated
  USING (false);

-- Owners may advance only their own bookings. No other update or row is
-- exposed through this endpoint. A predicate on old status makes replays safe.
CREATE FUNCTION public.shop_set_booking_status(booking_id text, requested_status text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  updated_rows integer;
BEGIN
  IF NOT public.quickrent_is_shop_manager() OR booking_id IS NULL OR length(booking_id) > 80 THEN
    RETURN false;
  END IF;
  IF requested_status = 'active' THEN
    UPDATE public.bookings b SET status = 'active'
    FROM public.vehicles v JOIN public.shops s ON s.id = v.shop_id
    WHERE b.id::text = booking_id AND b.vehicle_id = v.id
      AND (b.shop_id IS NULL OR b.shop_id = s.id)
      AND (b.owner_id IS NULL OR b.owner_id = s.owner_id)
      AND s.owner_id = auth.uid() AND b.status = 'pending';
  ELSIF requested_status = 'cancelled' THEN
    UPDATE public.bookings b SET status = 'cancelled'
    FROM public.vehicles v JOIN public.shops s ON s.id = v.shop_id
    WHERE b.id::text = booking_id AND b.vehicle_id = v.id
      AND (b.shop_id IS NULL OR b.shop_id = s.id)
      AND (b.owner_id IS NULL OR b.owner_id = s.owner_id)
      AND s.owner_id = auth.uid() AND b.status = 'pending';
  ELSIF requested_status = 'completed' THEN
    UPDATE public.bookings b SET status = 'completed'
    FROM public.vehicles v JOIN public.shops s ON s.id = v.shop_id
    WHERE b.id::text = booking_id AND b.vehicle_id = v.id
      AND (b.shop_id IS NULL OR b.shop_id = s.id)
      AND (b.owner_id IS NULL OR b.owner_id = s.owner_id)
      AND s.owner_id = auth.uid() AND b.status = 'active';
  ELSE
    RETURN false;
  END IF;
  GET DIAGNOSTICS updated_rows = ROW_COUNT;
  IF updated_rows = 1 AND requested_status IN ('completed', 'cancelled') THEN
    UPDATE public.vehicles v SET status = 'available'
    WHERE v.id = (SELECT b.vehicle_id FROM public.bookings b WHERE b.id::text = booking_id)
      AND v.status = 'rented'
      AND NOT EXISTS (SELECT 1 FROM public.bookings b WHERE b.vehicle_id = v.id
                      AND b.status IN ('pending', 'active', 'overdue'));
  END IF;
  RETURN updated_rows = 1;
END
$$;
REVOKE ALL ON FUNCTION public.shop_set_booking_status(text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.shop_set_booking_status(text, text) TO authenticated;

ALTER TABLE public.reviews ENABLE ROW LEVEL SECURITY;
CREATE POLICY quickrent_review_author_read_guard ON public.reviews AS RESTRICTIVE FOR SELECT TO anon, authenticated
  USING (customer_id::text = (SELECT public.quickrent_current_customer()));
CREATE POLICY quickrent_review_author_read ON public.reviews FOR SELECT TO authenticated
  USING (customer_id::text = (SELECT public.quickrent_current_customer()));
CREATE POLICY quickrent_review_author_insert_guard ON public.reviews AS RESTRICTIVE FOR INSERT TO anon, authenticated
  WITH CHECK (customer_id::text = (SELECT public.quickrent_current_customer()) AND rental_verified_at IS NOT NULL);
CREATE POLICY quickrent_review_author_insert ON public.reviews FOR INSERT TO authenticated
  WITH CHECK (customer_id::text = (SELECT public.quickrent_current_customer()) AND rental_verified_at IS NOT NULL);
CREATE POLICY quickrent_review_immutable_update ON public.reviews AS RESTRICTIVE FOR UPDATE TO anon, authenticated
  USING (false) WITH CHECK (false);
CREATE POLICY quickrent_review_immutable_delete ON public.reviews AS RESTRICTIVE FOR DELETE TO anon, authenticated
  USING (false);

CREATE FUNCTION public.quickrent_verify_rental_review() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN
    IF OLD.rental_verified_at IS NOT NULL THEN
      RAISE EXCEPTION 'Verified rental feedback cannot be changed' USING ERRCODE = '42501';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    NEW.rental_verified_at := NULL;
    RETURN NEW;
  END IF;

  IF NEW.customer_id IS NULL
     OR NEW.customer_id::text IS DISTINCT FROM public.quickrent_current_customer()
     OR NEW.rating IS NULL OR NEW.rating NOT BETWEEN 1 AND 5
     OR char_length(coalesce(NEW.comment, '')) > 1000
     OR NOT EXISTS (
       SELECT 1 FROM public.bookings b
       JOIN public.vehicles v ON v.id = b.vehicle_id
       JOIN public.shops s ON s.id = v.shop_id
       WHERE b.id = NEW.booking_id AND b.customer_id = NEW.customer_id
         AND b.vehicle_id = NEW.vehicle_id AND b.status = 'completed'
         AND s.owner_id <> (SELECT auth.uid())
     ) THEN
    RAISE EXCEPTION 'Feedback requires your own completed rental' USING ERRCODE = '42501';
  END IF;

  SELECT v.shop_id INTO NEW.shop_id FROM public.vehicles v WHERE v.id = NEW.vehicle_id;
  NEW.is_hidden := false;
  NEW.rental_verified_at := now();
  RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION public.quickrent_verify_rental_review() FROM PUBLIC;
CREATE TRIGGER zz_quickrent_verify_rental_review BEFORE INSERT OR UPDATE OR DELETE ON public.reviews
  FOR EACH ROW EXECUTE FUNCTION public.quickrent_verify_rental_review();

-- Public projection intentionally omits customer IDs, booking IDs and private
-- profile fields. The legacy review table remains visible only to its author.
CREATE VIEW public.verified_rental_reviews WITH (security_barrier=true) AS
  SELECT r.vehicle_id, v.shop_id, r.rating, r.comment, r.rental_verified_at AS verified_at
  FROM public.reviews r
  JOIN public.vehicles v ON v.id = r.vehicle_id
  JOIN public.shops s ON s.id = v.shop_id AND s.is_published
  WHERE r.rental_verified_at IS NOT NULL AND NOT r.is_hidden;
REVOKE ALL ON public.verified_rental_reviews FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.verified_rental_reviews TO anon, authenticated, service_role;

-- Keep feedback visible to its own shop while the public listing is paused.
CREATE VIEW public.shop_verified_reviews WITH (security_barrier=true) AS
  SELECT r.vehicle_id, v.shop_id, r.rating, r.comment, r.rental_verified_at AS verified_at
  FROM public.reviews r
  JOIN public.vehicles v ON v.id = r.vehicle_id AND v.shop_id = r.shop_id
  JOIN public.shops s ON s.id = v.shop_id AND s.owner_id = (SELECT auth.uid())
  WHERE r.rental_verified_at IS NOT NULL AND NOT r.is_hidden
    AND (SELECT public.quickrent_is_shop_manager());
REVOKE ALL ON public.shop_verified_reviews FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.shop_verified_reviews TO authenticated;
COMMIT;
