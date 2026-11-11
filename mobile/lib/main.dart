import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'core/api.dart';
import 'core/config.dart';
import 'core/providers.dart';
import 'core/router.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // Despierta la API mientras el usuario ve el login (Cloud Run escala a cero).
  unawaited(AdaptadsApi.warmUp(AppConfig.apiUrl));
  await Supabase.initialize(
    url: AppConfig.supabaseUrl,
    publishableKey: AppConfig.supabasePublishableKey,
  );
  // retry: null → sin reintentos automáticos de Riverpod (los errores se muestran con botón).
  runApp(ProviderScope(retry: (_, _) => null, child: const AdaptadsApp()));
}

class AdaptadsApp extends ConsumerWidget {
  const AdaptadsApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    // Al cambiar de sesión, se recargan perfil y organizaciones.
    // Solo en login/logout reales (no en el evento inicial ni en el refresh del token),
    // para no pedir /me dos veces al abrir la app.
    ref.listen(authStateProvider, (_, next) {
      final event = next.value?.event;
      if (event == AuthChangeEvent.signedIn || event == AuthChangeEvent.signedOut) {
        ref.invalidate(meProvider);
      }
    });

    final scheme = ColorScheme.fromSeed(seedColor: const Color(0xFF1877F2));
    return MaterialApp.router(
      title: 'AdaptAds',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(colorScheme: scheme, useMaterial3: true),
      darkTheme: ThemeData(
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF1877F2),
          brightness: Brightness.dark,
        ),
        useMaterial3: true,
      ),
      routerConfig: ref.watch(routerProvider),
    );
  }
}
