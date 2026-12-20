BEGIN;

ALTER TABLE public.customers ENABLE ROW LEVEL SECURITY;
CREATE POLICY quickrent_customer_read_guard ON public.customers AS RESTRICTIVE FOR SELECT TO anon, authenticated
  USING (id::text = (SELECT public.quickrent_current_customer()));
CREATE POLICY quickrent_customer_read ON public.customers FOR SELECT TO authenticated
  USING (id::text = (SELECT public.quickrent_current_customer()));
CREATE POLICY quickrent_customer_insert_guard ON public.customers AS RESTRICTIVE FOR INSERT TO anon, authenticated
  WITH CHECK (false);
CREATE POLICY quickrent_customer_edit_guard ON public.customers AS RESTRICTIVE FOR UPDATE TO anon, authenticated
  USING (false) WITH CHECK (false);
CREATE POLICY quickrent_customer_delete_guard ON public.customers AS RESTRICTIVE FOR DELETE TO anon, authenticated
  USING (false);

-- A verified rider can set up only their own customer record. A retry returns
-- the original account. Never link by an unverified form address or change roles.
CREATE FUNCTION public.quickrent_rider_account(rider_name text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
  caller uuid := auth.uid();
  verified_email text;
  rider public.customers%ROWTYPE;
  profile public.profiles%ROWTYPE;
BEGIN
  IF caller IS NULL OR NOT coalesce(char_length(btrim(rider_name)) BETWEEN 1 AND 100, false) THEN
    RETURN NULL;
  END IF;
  SELECT u.email INTO verified_email FROM auth.users u
    WHERE u.id = caller AND u.email_confirmed_at IS NOT NULL
      AND u.raw_user_meta_data->'quickrent_storefront' IS NULL
    FOR UPDATE;
  IF verified_email IS NULL OR EXISTS (SELECT 1 FROM public.shop_profiles WHERE owner_id = caller) THEN
    RETURN NULL;
  END IF;
  SELECT * INTO profile FROM public.profiles WHERE id = caller;
  IF FOUND THEN
    IF profile.role IS DISTINCT FROM 'customer' THEN RETURN NULL; END IF;
    SELECT * INTO rider FROM public.customers WHERE id = profile.customer_id;
    IF NOT FOUND THEN RETURN NULL; END IF;
  ELSE
    INSERT INTO public.customers(name, email, phone, city, total_rentals, total_spent)
      VALUES (btrim(rider_name), verified_email, '', '', 0, 0) RETURNING * INTO rider;
    INSERT INTO public.profiles(id, role, customer_id) VALUES (caller, 'customer', rider.id);
  END IF;
  RETURN jsonb_build_object('id', rider.id, 'name', rider.name, 'email', verified_email);
END
$$;
REVOKE ALL ON FUNCTION public.quickrent_rider_account(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.quickrent_rider_account(text) TO authenticated;

COMMIT;
