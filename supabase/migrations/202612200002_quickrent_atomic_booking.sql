BEGIN;

-- Booking determines price from a row locked for the full transaction. This
-- deliberately retains the product's single-open-rental model; no date-based
-- reservation calendar is implied by this function.
CREATE FUNCTION public.create_marketplace_booking(
  vehicle_key text, pickup_date date, return_date date, route jsonb DEFAULT '{}'::jsonb
) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  rider public.profiles.customer_id%TYPE;
  selected_vehicle public.vehicles%ROWTYPE;
  reference text;
  total numeric;
  pickup_name text;
  dropoff_name text;
  pickup_lat numeric;
  pickup_lng numeric;
  dropoff_lat numeric;
  dropoff_lng numeric;
  route_km numeric;
  route_minutes integer;
BEGIN
  SELECT p.customer_id INTO rider FROM public.profiles p
    WHERE p.id = auth.uid() AND p.role = 'customer';
  -- Staff can book on behalf of an existing customer. The role is stored in
  -- the protected profile. Rider requests always use their own identity.
  IF rider IS NULL AND EXISTS (SELECT 1 FROM public.profiles p
                               WHERE p.id = auth.uid() AND p.role = 'admin') THEN
    SELECT c.id INTO rider FROM public.customers c WHERE c.id::text = route->>'customer_key';
    SELECT jsonb_build_object('pickup_location',s.address,'dropoff_location',s.address,
        'pickup_latitude',s.latitude,'dropoff_latitude',s.latitude,
        'pickup_longitude',s.longitude,'dropoff_longitude',s.longitude,'distance_km',0)
      INTO route FROM public.vehicles v JOIN public.shop_profiles s ON s.id = v.shop_id
      WHERE v.id::text = vehicle_key AND s.is_published;
  END IF;
  IF rider IS NULL THEN
    RETURN jsonb_build_object('success',false,'error','Sign in as a rider to book a vehicle');
  END IF;
  IF pickup_date IS NULL OR return_date IS NULL OR
     pickup_date < timezone('Asia/Kolkata', now())::date OR
     return_date <= pickup_date OR return_date - pickup_date > 365 THEN
    RETURN jsonb_build_object('success',false,'error','Choose valid rental dates');
  END IF;
  IF jsonb_typeof(route) IS DISTINCT FROM 'object' THEN
    RETURN jsonb_build_object('success',false,'error','Choose valid pickup and drop-off details');
  END IF;
  BEGIN
    pickup_name := btrim(route->>'pickup_location');
    dropoff_name := btrim(route->>'dropoff_location');
    pickup_lat := (route->>'pickup_latitude')::numeric;
    pickup_lng := (route->>'pickup_longitude')::numeric;
    dropoff_lat := (route->>'dropoff_latitude')::numeric;
    dropoff_lng := (route->>'dropoff_longitude')::numeric;
    route_km := (route->>'distance_km')::numeric;
    route_minutes := (route->>'estimated_duration_minutes')::integer;
  EXCEPTION WHEN invalid_text_representation OR numeric_value_out_of_range THEN
    RETURN jsonb_build_object('success',false,'error','Choose valid pickup and drop-off details');
  END;
  IF NOT coalesce(
      char_length(pickup_name) BETWEEN 1 AND 240
      AND char_length(dropoff_name) BETWEEN 1 AND 240
      AND pickup_lat BETWEEN -90 AND 90 AND dropoff_lat BETWEEN -90 AND 90
      AND pickup_lng BETWEEN -180 AND 180 AND dropoff_lng BETWEEN -180 AND 180
      AND route_km BETWEEN 0 AND 50000 AND (route_minutes IS NULL OR route_minutes BETWEEN 0 AND 100000),
      false) THEN
    RETURN jsonb_build_object('success',false,'error','Choose valid pickup and drop-off details');
  END IF;
  IF vehicle_key IS NULL OR char_length(vehicle_key) > 80 THEN
    RETURN jsonb_build_object('success',false,'error','Vehicle is unavailable');
  END IF;

  SELECT v.* INTO selected_vehicle FROM public.vehicles v
  JOIN public.shop_profiles s ON s.id = v.shop_id
  WHERE v.id::text = vehicle_key AND s.is_published AND s.owner_id <> auth.uid()
  FOR UPDATE OF v FOR SHARE OF s;

  IF NOT FOUND OR selected_vehicle.status IS DISTINCT FROM 'available'
     OR selected_vehicle.daily_rate IS NULL OR NOT (selected_vehicle.daily_rate::numeric BETWEEN 0.01 AND 1000000)
     OR EXISTS (SELECT 1 FROM public.bookings b
                WHERE b.vehicle_id = selected_vehicle.id AND b.status IN ('pending','active','overdue')) THEN
    RETURN jsonb_build_object('success',false,'error','Vehicle is unavailable');
  END IF;

  total := round((return_date-pickup_date) * selected_vehicle.daily_rate::numeric, 2);
  reference := 'BK-' || upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 12));

  INSERT INTO public.bookings(
    booking_ref, customer_id, vehicle_id, start_date, end_date, total_amount,
    pickup_location, dropoff_location, pickup_latitude, pickup_longitude,
    dropoff_latitude, dropoff_longitude, distance_km, estimated_duration_minutes,
    status, payment_status
  ) VALUES (
    reference, rider, selected_vehicle.id, pickup_date, return_date, total,
    pickup_name, dropoff_name, pickup_lat, pickup_lng,
    dropoff_lat, dropoff_lng, route_km, route_minutes, 'pending', 'pending'
  );

  UPDATE public.vehicles SET status = 'rented' WHERE id = selected_vehicle.id;
  RETURN jsonb_build_object('success',true,'booking_ref',reference,'total_amount',total);
END
$$;
REVOKE ALL ON FUNCTION public.create_marketplace_booking(text, date, date, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_marketplace_booking(text, date, date, jsonb) TO authenticated;

COMMIT;
