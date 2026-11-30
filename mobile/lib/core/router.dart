import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import '../features/auth/login_page.dart';
import '../features/organizations/business_settings_page.dart';
import '../features/organizations/onboarding_page.dart';
import '../features/plans/plan_detail_page.dart';
import '../features/plans/plan_form_page.dart';
import '../features/plans/plans_page.dart';
import '../features/plans/structure_page.dart';
import '../features/agent/interview_page.dart';
import '../features/usage/usage_page.dart';
import 'providers.dart';

/// Notifica a go_router cuando cambia la sesión (login / logout).
class _AuthRefresh extends ChangeNotifier {
  _AuthRefresh(Stream<AuthState> stream) {
    _sub = stream.listen((_) => notifyListeners());
  }

  late final StreamSubscription<AuthState> _sub;

  @override
  void dispose() {
    _sub.cancel();
    super.dispose();
  }
}

final routerProvider = Provider<GoRouter>((ref) {
  final auth = ref.watch(supabaseProvider).auth;
  final refresh = _AuthRefresh(auth.onAuthStateChange);
  ref.onDispose(refresh.dispose);

  return GoRouter(
    initialLocation: '/',
    refreshListenable: refresh,
    redirect: (context, state) {
      final logged = auth.currentSession != null;
      final atLogin = state.matchedLocation == '/login';
      if (!logged) return atLogin ? null : '/login';
      if (atLogin) return '/';
      return null;
    },
    routes: [
      GoRoute(path: '/login', builder: (_, _) => const LoginPage()),
      GoRoute(path: '/onboarding', builder: (_, _) => const OnboardingPage()),
      GoRoute(path: '/uso', builder: (_, _) => const UsagePage()),
      GoRoute(path: '/negocio', builder: (_, _) => const BusinessSettingsPage()),
      GoRoute(
        path: '/asistente',
        builder: (_, s) => InterviewPage(planId: s.uri.queryParameters['plan']),
      ),
      GoRoute(
        path: '/',
        builder: (_, _) => const PlansPage(),
        routes: [
          GoRoute(
            path: 'planes/nuevo',
            builder: (_, s) => PlanFormPage(
              initialObjetivo: (s.extra as Map<String, dynamic>?)?['objetivo'] as String?,
            ),
          ),
          GoRoute(
            path: 'planes/:id',
            builder: (_, s) => PlanDetailPage(planId: s.pathParameters['id']!),
            routes: [
              GoRoute(
                path: 'estructura',
                builder: (_, s) => CampaignStructurePage(planId: s.pathParameters['id']!),
              ),
              GoRoute(
                path: 'editar',
                builder: (_, s) => PlanFormPage(planId: s.pathParameters['id']),
              ),
            ],
          ),
        ],
      ),
    ],
  );
});
