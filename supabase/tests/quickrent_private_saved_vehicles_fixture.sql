CREATE ROLE anon;
CREATE ROLE authenticated;
CREATE ROLE service_role BYPASSRLS;
CREATE TABLE public.wishlists(id text PRIMARY KEY);
CREATE TABLE public.wishlist(id text PRIMARY KEY);
INSERT INTO public.wishlists VALUES ('existing-fixture');
CREATE VIEW public.public_profiles AS SELECT 'legacy'::text AS id;
CREATE VIEW public.vehicle_ratings AS SELECT 'legacy'::text AS id;
CREATE VIEW public.marketplace_shops AS SELECT 'published'::text AS id;
CREATE VIEW public.verified_rental_reviews AS SELECT 5 AS rating;
GRANT ALL ON public.wishlists, public.wishlist TO PUBLIC, anon, authenticated;
GRANT SELECT ON public.public_profiles, public.vehicle_ratings,
  public.marketplace_shops, public.verified_rental_reviews TO anon, authenticated;
CREATE FUNCTION public.admin_user_stats() RETURNS json
LANGUAGE sql SECURITY DEFINER AS $$ SELECT '{}'::json $$;
GRANT EXECUTE ON FUNCTION public.admin_user_stats() TO anon, authenticated;
CREATE FUNCTION public.quickrent_verify_rental_review() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER AS $$ BEGIN RETURN NEW; END $$;
CREATE TABLE public.reviews(id text PRIMARY KEY);
CREATE TRIGGER review_check BEFORE INSERT ON public.reviews
FOR EACH ROW EXECUTE FUNCTION public.quickrent_verify_rental_review();
GRANT INSERT ON public.reviews TO authenticated;
