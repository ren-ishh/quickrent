BEGIN;

-- A deliberate public projection, not anonymous access to the vehicle table.
CREATE VIEW public.marketplace_vehicles WITH (security_barrier=true) AS
 SELECT v.id, v.name, v.type, v.brand, v.year, v.daily_rate, v.status,
        v.latitude, v.longitude, v.shop_id, v.description, v.body_style, v.tier
 FROM public.vehicles v
 JOIN public.shop_profiles s ON s.id = v.shop_id AND s.is_published;
CREATE VIEW public.marketplace_shop_ratings WITH (security_barrier=true) AS
 SELECT shop_id, round(avg(rating)::numeric, 1) AS rating_avg, count(*) AS rating_count
 FROM public.verified_rental_reviews GROUP BY shop_id;
CREATE VIEW public.marketplace_vehicle_ratings WITH (security_barrier=true) AS
 SELECT vehicle_id, shop_id, round(avg(rating)::numeric, 1) AS rating_avg, count(*) AS rating_count
 FROM public.verified_rental_reviews GROUP BY vehicle_id, shop_id;
REVOKE ALL ON public.marketplace_vehicles, public.marketplace_shop_ratings,
  public.marketplace_vehicle_ratings FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.marketplace_vehicles, public.marketplace_shop_ratings,
  public.marketplace_vehicle_ratings TO anon, authenticated, service_role;

-- A rider may cancel their own unpaid pending request. Existing paid rentals
-- must be handled by support and cannot imply or trigger an automatic refund.
CREATE FUNCTION public.cancel_marketplace_booking(booking_key text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE updated_vehicle public.vehicles.id%TYPE;
BEGIN
  IF auth.uid() IS NULL OR booking_key IS NULL OR char_length(booking_key) > 80 THEN RETURN false; END IF;
  UPDATE public.bookings b SET status = 'cancelled'
  FROM public.vehicles v
  WHERE b.id::text = booking_key AND b.vehicle_id = v.id AND v.shop_id IS NOT NULL
    AND b.customer_id::text = public.quickrent_current_customer()
    AND b.status = 'pending' AND b.payment_status = 'pending'
  RETURNING b.vehicle_id INTO updated_vehicle;
  IF NOT FOUND THEN RETURN false; END IF;
  UPDATE public.vehicles v SET status = 'available'
    WHERE v.id = updated_vehicle AND v.status = 'rented'
    AND NOT EXISTS (SELECT 1 FROM public.bookings b WHERE b.vehicle_id = v.id
                    AND b.status IN ('pending', 'active', 'overdue'));
  RETURN true;
END
$$;
REVOKE ALL ON FUNCTION public.cancel_marketplace_booking(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.cancel_marketplace_booking(text) TO authenticated;

-- RLS governs ownership. A vendor still cannot edit an allocated vehicle's
-- advertised rate/availability directly; the booking RPC owns these transitions.
CREATE FUNCTION public.quickrent_vehicle_open_rental_guard()
RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
  IF current_user IN ('authenticated','anon') AND OLD.shop_id IS NOT NULL AND
     (OLD.status IS DISTINCT FROM NEW.status OR OLD.daily_rate IS DISTINCT FROM NEW.daily_rate)
     AND EXISTS (SELECT 1 FROM public.bookings b WHERE b.vehicle_id = OLD.id
                 AND b.status IN ('pending','active','overdue')) THEN
    RAISE EXCEPTION 'The rate and availability of a booked vehicle are locked' USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER quickrent_locked_vehicle BEFORE UPDATE OF status, daily_rate ON public.vehicles
 FOR EACH ROW EXECUTE FUNCTION public.quickrent_vehicle_open_rental_guard();

COMMIT;
