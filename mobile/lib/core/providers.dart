import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'api.dart';
import 'config.dart';
import 'models.dart';

final supabaseProvider = Provider<SupabaseClient>((ref) => Supabase.instance.client);

/// Cambios de sesión (login, logout, refresh de token).
final authStateProvider = StreamProvider<AuthState>(
  (ref) => ref.watch(supabaseProvider).auth.onAuthStateChange,
);

/// Organización elegida manualmente (null = la primera del usuario).
class SelectedOrg extends Notifier<String?> {
  @override
  String? build() => null;

  void select(String? id) => state = id;
}

final selectedOrgProvider = NotifierProvider<SelectedOrg, String?>(SelectedOrg.new);

final Provider<AdaptadsApi> apiProvider = Provider<AdaptadsApi>((ref) {
  final auth = ref.watch(supabaseProvider).auth;
  return AdaptadsApi(
    baseUrl: AppConfig.apiUrl,
    accessToken: () => auth.currentSession?.accessToken,
    organizationId: () => ref.read(currentOrgProvider)?.id,
  );
});

final FutureProvider<Me> meProvider = FutureProvider<Me>((ref) => ref.watch(apiProvider).me());

final Provider<Organization?> currentOrgProvider = Provider<Organization?>((ref) {
  final orgs = ref.watch(meProvider).value?.organizaciones ?? const [];
  if (orgs.isEmpty) return null;
  final selected = ref.watch(selectedOrgProvider);
  return orgs.firstWhere((o) => o.id == selected, orElse: () => orgs.first);
});

final industriesProvider = FutureProvider<List<Industry>>(
  (ref) => ref.watch(apiProvider).industries(),
);

final plansProvider = FutureProvider.autoDispose<List<Plan>>((ref) {
  ref.watch(currentOrgProvider.select((o) => o?.id));
  return ref.watch(apiProvider).plans();
});

final planProvider = FutureProvider.autoDispose.family<Plan, String>(
  (ref, id) => ref.watch(apiProvider).plan(id),
);

final metaStatusProvider = FutureProvider.autoDispose.family<MetaStatus, String>(
  (ref, id) => ref.watch(apiProvider).metaStatus(id),
);
