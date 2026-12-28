ALTER TABLE public.data_providers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.countries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.competitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.seasons ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.venues ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.teams ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fixtures ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.team_statistics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fixture_statistics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.head_to_head ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.odds_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_sync_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_payloads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.model_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.model_parameters ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prediction_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.predictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prediction_selections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prediction_features ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prediction_evaluations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.model_backtests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.match_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prediction_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.performance_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.market_performance ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.league_performance ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.system_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.automation_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.automation_job_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.system_alerts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.accumulators ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.accumulator_legs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.booking_integrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.booking_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.booking_codes ENABLE ROW LEVEL SECURITY;

CREATE POLICY "public_read_countries" ON public.countries FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_countries" ON public.countries FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_competitions" ON public.competitions FOR SELECT TO anon, authenticated USING (is_active = true OR public.gc_is_admin());
CREATE POLICY "admin_write_competitions" ON public.competitions FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_seasons" ON public.seasons FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_seasons" ON public.seasons FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_teams" ON public.teams FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_teams" ON public.teams FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_venues" ON public.venues FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_venues" ON public.venues FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_fixtures" ON public.fixtures FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_fixtures" ON public.fixtures FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_team_statistics" ON public.team_statistics FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_team_statistics" ON public.team_statistics FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_fixture_statistics" ON public.fixture_statistics FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_fixture_statistics" ON public.fixture_statistics FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_head_to_head" ON public.head_to_head FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_head_to_head" ON public.head_to_head FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_odds_snapshots" ON public.odds_snapshots FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_odds_snapshots" ON public.odds_snapshots FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_published_predictions" ON public.predictions FOR SELECT TO anon, authenticated USING (is_published = true OR public.gc_is_admin());
CREATE POLICY "admin_write_predictions" ON public.predictions FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_prediction_selections" ON public.prediction_selections FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_prediction_selections" ON public.prediction_selections FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_match_results" ON public.match_results FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_match_results" ON public.match_results FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_prediction_results" ON public.prediction_results FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_write_prediction_results" ON public.prediction_results FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "public_read_performance_snapshots" ON public.performance_snapshots FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "public_read_market_performance" ON public.market_performance FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "public_read_league_performance" ON public.league_performance FOR SELECT TO anon, authenticated USING (true);

CREATE POLICY "public_read_model_versions" ON public.model_versions FOR SELECT TO anon, authenticated USING (is_active = true OR public.gc_is_admin());
CREATE POLICY "admin_write_model_versions" ON public.model_versions FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "admin_read_model_parameters" ON public.model_parameters FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_write_model_parameters" ON public.model_parameters FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "admin_read_prediction_runs" ON public.prediction_runs FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_write_prediction_runs" ON public.prediction_runs FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "admin_read_prediction_features" ON public.prediction_features FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_write_prediction_features" ON public.prediction_features FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "public_read_prediction_evaluations" ON public.prediction_evaluations FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY "admin_read_model_backtests" ON public.model_backtests FOR SELECT TO authenticated USING (public.gc_is_admin());

CREATE POLICY "admin_read_provider_metadata" ON public.data_providers FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_write_provider_metadata" ON public.data_providers FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "admin_read_sync_logs" ON public.provider_sync_logs FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_read_provider_payloads" ON public.provider_payloads FOR SELECT TO authenticated USING (public.gc_is_admin());

CREATE POLICY "owner_read_profile" ON public.profiles FOR SELECT TO authenticated USING (id = auth.uid() OR public.gc_is_admin());
CREATE POLICY "owner_update_profile" ON public.profiles FOR UPDATE TO authenticated USING (id = auth.uid()) WITH CHECK (id = auth.uid());
CREATE POLICY "admin_insert_profile" ON public.profiles FOR INSERT TO authenticated WITH CHECK (public.gc_is_admin());

CREATE POLICY "owner_read_role" ON public.user_roles FOR SELECT TO authenticated USING (user_id = auth.uid() OR public.gc_is_admin());
CREATE POLICY "admin_write_roles" ON public.user_roles FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "owner_read_subscription" ON public.subscriptions FOR SELECT TO authenticated USING (user_id = auth.uid() OR public.gc_is_admin());
CREATE POLICY "admin_write_subscription" ON public.subscriptions FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "admin_read_non_secret_settings" ON public.system_settings FOR SELECT TO authenticated USING (public.gc_is_admin() AND is_secret = false);
CREATE POLICY "admin_write_settings" ON public.system_settings FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());

CREATE POLICY "admin_read_jobs" ON public.automation_jobs FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_write_jobs" ON public.automation_jobs FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "admin_read_job_runs" ON public.automation_job_runs FOR SELECT TO authenticated USING (public.gc_is_admin());
CREATE POLICY "admin_write_job_runs" ON public.automation_job_runs FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "owner_read_audit_logs" ON public.audit_logs FOR SELECT TO authenticated USING (user_id = auth.uid() OR public.gc_is_admin());
CREATE POLICY "admin_read_alerts" ON public.system_alerts FOR SELECT TO authenticated USING (public.gc_is_admin());

CREATE POLICY "owner_crud_accumulators" ON public.accumulators FOR ALL TO authenticated USING (user_id = auth.uid() OR public.gc_is_admin()) WITH CHECK (user_id = auth.uid() OR public.gc_is_admin());
CREATE POLICY "owner_crud_accumulator_legs" ON public.accumulator_legs FOR ALL TO authenticated USING (public.gc_is_admin() OR EXISTS (SELECT 1 FROM public.accumulators a WHERE a.id = accumulator_id AND a.user_id = auth.uid())) WITH CHECK (public.gc_is_admin() OR EXISTS (SELECT 1 FROM public.accumulators a WHERE a.id = accumulator_id AND a.user_id = auth.uid()));
CREATE POLICY "public_read_booking_integrations" ON public.booking_integrations FOR SELECT TO anon, authenticated USING (is_active = true OR public.gc_is_admin());
CREATE POLICY "admin_write_booking_integrations" ON public.booking_integrations FOR ALL TO authenticated USING (public.gc_is_admin()) WITH CHECK (public.gc_is_admin());
CREATE POLICY "owner_crud_booking_requests" ON public.booking_requests FOR ALL TO authenticated USING (user_id = auth.uid() OR public.gc_is_admin()) WITH CHECK (user_id = auth.uid() OR public.gc_is_admin());
CREATE POLICY "owner_crud_booking_codes" ON public.booking_codes FOR ALL TO authenticated USING (user_id = auth.uid() OR public.gc_is_admin()) WITH CHECK (user_id = auth.uid() OR public.gc_is_admin());

CREATE OR REPLACE FUNCTION public.gc_handle_new_user()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO public.profiles (id, email, display_name)
    VALUES (NEW.id, NEW.email, COALESCE(NEW.raw_user_meta_data->>'display_name', split_part(NEW.email, '@', 1)))
    ON CONFLICT (id) DO NOTHING;
    INSERT INTO public.user_roles (user_id, role) VALUES (NEW.id, 'user') ON CONFLICT (user_id) DO NOTHING;
    INSERT INTO public.subscriptions (user_id, plan, status) VALUES (NEW.id, 'free', 'active') ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created AFTER INSERT ON auth.users FOR EACH ROW EXECUTE FUNCTION public.gc_handle_new_user();
