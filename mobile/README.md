# mobile/ — App AdaptAds (Flutter)

App Android/iOS que consume **solo** la API propia (`backend/`). Supabase se usa únicamente para el login.

## Pantallas
| Ruta | Pantalla |
|---|---|
| `/login` | Ingreso y registro (Supabase Auth, email + contraseña) |
| `/onboarding` | Registro del negocio (organización + rubro) la primera vez |
| `/` | Mis planes (selector de organización si hay varias) |
| `/planes/nuevo`, `/planes/:id/editar` | Formulario de plan |
| `/planes/:id` | Detalle: canales, **Simular / Optimizar**, **Lanzar a Meta** (en pausa) con estado en vivo |

## Estructura
```
lib/
├─ main.dart            # inicializa Supabase, ProviderScope y tema
├─ core/                # config, cliente API (dio), modelos, providers (Riverpod), router (go_router)
├─ features/            # auth, organizations, plans
└─ shared/ui.dart       # formatos (S/ 1,234.50), snackbars, chips de estado
```

## Desarrollo
```bash
flutter pub get
flutter run                       # en el celular conectado por USB
flutter test && flutter analyze
```
Apuntar a otro backend: `flutter run --dart-define=API_URL=http://192.168.1.10:8000`.

## APK
- Local: `flutter build apk --release` → `build/app/outputs/flutter-apk/app-release.apk`.
- CI: cada push/PR con cambios en `mobile/` genera el APK como artefacto en GitHub Actions (workflow `mobile`).
