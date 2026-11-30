import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'api.dart';
import 'config.dart';
import 'models.dart';
import 'models_adaptive.dart';
import 'models_ai.dart';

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

/// Id de la organización activa para la cabecera X-Organization-Id.
///
/// Es un contenedor simple, SIN dependencias: el interceptor de la API no puede leer
/// `currentOrgProvider`, porque este depende de `meProvider`, que a su vez usa la API.
/// Ese ciclo hacía que Riverpod abortara `GET /me` antes de enviarlo (falso "sin conexión").
class ActiveOrgHolder {
  String? id;
}

final activeOrgHolderProvider = Provider<ActiveOrgHolder>((ref) => ActiveOrgHolder());

final apiProvider = Provider<AdaptadsApi>((ref) {
  final auth = ref.watch(supabaseProvider).auth;
  final holder = ref.watch(activeOrgHolderProvider);
  return AdaptadsApi(
    baseUrl: AppConfig.apiUrl,
    accessToken: () => auth.currentSession?.accessToken,
    organizationId: () => holder.id,
  );
});

final meProvider = FutureProvider<Me>((ref) => ref.watch(apiProvider).me());

final currentOrgProvider = Provider<Organization?>((ref) {
  final orgs = ref.watch(meProvider).value?.organizaciones ?? const [];
  final selected = ref.watch(selectedOrgProvider);
  final org = orgs.isEmpty
      ? null
      : orgs.firstWhere((o) => o.id == selected, orElse: () => orgs.first);
  ref.read(activeOrgHolderProvider).id = org?.id; // sincroniza la cabecera
  return org;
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

final latestProposalProvider = FutureProvider.autoDispose.family<Proposal?, String>(
  (ref, id) => ref.watch(apiProvider).latestProposal(id),
);

/// Días hacia atrás del dashboard de uso (7, 30 o 90).
class UsageRange extends Notifier<int> {
  @override
  int build() => 30;

  void set(int days) => state = days;
}

final usageRangeProvider = NotifierProvider<UsageRange, int>(UsageRange.new);

final usageProvider = FutureProvider.autoDispose<Usage>((ref) {
  ref.watch(currentOrgProvider.select((o) => o?.id));
  final days = ref.watch(usageRangeProvider);
  final hasta = DateTime.now();
  return ref
      .watch(apiProvider)
      .usage(
        desde: hasta.subtract(Duration(days: days - 1)),
        hasta: hasta,
      );
});

final creativesProvider = FutureProvider.autoDispose.family<CreativesPreview, String>(
  (ref, id) => ref.watch(apiProvider).creatives(id),
);

final resultsProvider = FutureProvider.autoDispose.family<PlanResults, String>(
  (ref, id) => ref.watch(apiProvider).results(id),
);

final decisionsProvider = FutureProvider.autoDispose.family<List<AgentDecision>, String>(
  (ref, id) => ref.watch(apiProvider).decisions(id),
);

final leadsProvider = FutureProvider.autoDispose.family<List<LeadInfo>, String>(
  (ref, id) => ref.watch(apiProvider).leads(id),
);

final structureProvider = FutureProvider.autoDispose.family<Map<String, dynamic>, String>(
  (ref, id) => ref.watch(apiProvider).structure(id),
);
