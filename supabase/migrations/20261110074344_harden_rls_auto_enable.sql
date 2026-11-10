-- public.rls_auto_enable() es la función del event trigger `ensure_rls` creado por Supabase.
-- No debe poder invocarse vía /rest/v1/rpc; el event trigger sigue funcionando sin este permiso.
revoke execute on function public.rls_auto_enable() from public, anon, authenticated;
