# Security

- Never place `SUPABASE_SERVICE_ROLE_KEY`, provider API keys or `DATABASE_URL` in `NEXT_PUBLIC_*` variables or browser bundles.
- Supabase JWT verification happens in `services/api/app/security/auth.py`; admin operations require the `admin` role and write audit logs via `record_audit`.
- RLS policies in `supabase/migrations/20260101000001_rls_policies.sql` and `20260101000003_basketball_and_pool.sql` restrict public reads to published predictions/strategy picks and admin writes to admins.
- Provider adapters use server-side HTTP clients with timeouts, retries and rate limiting; unknown fields are ignored and unsupported capabilities are declared explicitly.
- Emergency pause (`emergency_pause` setting) stops all automated jobs; repeated job failures auto-pause the offending job and raise a `SystemAlert`.
- SportyBet code creation sends resolved selections to the booking-code share endpoint and records the returned code. It does not submit a wager, stake amount, payment, or account credentials.
- Code creation is restricted to authenticated owners of saved accumulators; the service resolves every selected leg against the current schedule and fails closed if any leg is unavailable or unsupported.
- Keep `DEVELOPMENT_SEED_DATA` clearly labelled; never seed fabricated live fixtures, predictions or graded results into production.
