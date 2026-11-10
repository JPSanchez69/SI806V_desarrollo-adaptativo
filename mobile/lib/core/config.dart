/// Configuración de la app. Se puede sobrescribir al compilar con
/// `--dart-define=API_URL=...` (por ejemplo, para apuntar a un backend local).
///
/// La publishable key de Supabase está diseñada para clientes públicos (no es un
/// secreto): solo permite lo que RLS autoriza, y los datos de negocio van por la API.
class AppConfig {
  static const apiUrl = String.fromEnvironment(
    'API_URL',
    defaultValue: 'https://adaptads-api-2yskqouhoq-rj.a.run.app',
  );
  static const supabaseUrl = String.fromEnvironment(
    'SUPABASE_URL',
    defaultValue: 'https://hqfqojhkmycildczivow.supabase.co',
  );
  static const supabasePublishableKey = String.fromEnvironment(
    'SUPABASE_PUBLISHABLE_KEY',
    defaultValue: 'sb_publishable_4hU0HU57SJukpvJzKKgugw_xd3U_gfv',
  );
}
