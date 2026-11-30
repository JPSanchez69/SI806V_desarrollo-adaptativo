// Ninguna pantalla debe mostrar "BOTTOM/RIGHT OVERFLOWED": se prueban en un celular pequeño
// (360×640) y con la letra al 130 %, que es donde aparecen los desbordes. Flutter reporta cada
// desborde como una excepción, así que la prueba falla si alguno ocurre.

import 'package:adaptads/core/api.dart';
import 'package:adaptads/core/models.dart';
import 'package:adaptads/core/models_adaptive.dart';
import 'package:adaptads/core/models_ai.dart';
import 'package:adaptads/core/providers.dart';
import 'package:adaptads/features/agent/interview_page.dart';
import 'package:adaptads/features/creatives/ads_card.dart';
import 'package:adaptads/features/organizations/onboarding_page.dart';
import 'package:adaptads/features/plans/plan_detail_page.dart';
import 'package:adaptads/features/plans/plans_page.dart';
import 'package:adaptads/features/plans/structure_page.dart';
import 'package:adaptads/features/organizations/business_settings_page.dart';
import 'package:adaptads/features/plans/plan_form_page.dart';
import 'package:adaptads/features/results/leads_card.dart';
import 'package:adaptads/features/results/results_card.dart';
import 'package:adaptads/features/usage/usage_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show Override;
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';

const _sizes = [Size(360, 640), Size(412, 915)];
const _escalas = [1.0, 1.3];

final _plan = Plan.fromJson({
  'id': 'p1',
  'nombre': 'Campaña de Navidad para la pollería del barrio con delivery',
  'objetivo': 'LEADS',
  'presupuesto_total': 900,
  'presupuesto_asignado': 900,
  'presupuesto_disponible': 0,
  'moneda': 'PEN',
  'fecha_inicio': '2026-11-10',
  'fecha_fin': '2026-11-30',
  'estado': 'ACTIVO',
  'total_canales': 2,
  'es_demo': true,
});

final _resultados = PlanResults.fromJson({
  'simulado': true,
  'dias': [
    for (var i = 1; i <= 14; i++)
      {
        'fecha': '2026-11-${(9 + i).toString().padLeft(2, '0')}',
        'impresiones': 3000 + i * 40,
        'clics': 40 + i,
        'gasto': '${30 + i}.50',
        'resultados': (i * 7) % 23 + 1,
      },
  ],
  'anuncios': [
    for (final c in ['FACEBOOK', 'INSTAGRAM'])
      for (var v = 1; v <= 2; v++)
        {
          'tipo_canal': c,
          'variante': v,
          'impresiones': 123456,
          'clics': 1234,
          'gasto': '1234.56',
          'resultados': 321,
          'ctr': 0.0134,
          'costo_por_resultado': '12.34',
        },
  ],
  'totales': {
    'fecha': '2026-11-23',
    'impresiones': 1234567,
    'clics': 12345,
    'gasto': '12345.67',
    'resultados': 1234,
  },
  'prediccion': {
    'resultados_acumulados': 1234,
    'resultados_esperados': 2345,
    'rango': [2100, 2600],
    'costo_por_resultado': '10.00',
  },
});

final _decisiones = [
  for (final t in ['REDISTRIBUIR', 'PAUSAR_VARIANTE', 'PREDICCION', 'APRENDIZAJE'])
    AgentDecision.fromJson({
      'id': t,
      'tipo': t,
      'motivo':
          'Resultados por sol: FACEBOOK 0.54, INSTAGRAM 0.28. FACEBOOK tiene 97 % de '
          'probabilidad de ser el mejor canal, así que recibe S/ 167.16 más del presupuesto.',
      'detalle': <String, dynamic>{},
      'aplicada': true,
      'simulada': true,
      'dia': '2026-11-21',
      'creada': '2026-11-21T10:00:00Z',
    }),
];

final _creativos = CreativesPreview.fromJson({
  'imagen_url': null,
  'tiene_imagen': false,
  'destino_tipo': 'LANDING',
  'destino_url': 'https://adaptads-landings.adaptads.workers.dev/mesic-ventas-db54',
  'pagina': 'Mesic',
  'anuncios': [
    {
      'tipo_canal': 'FACEBOOK',
      'variante': 1,
      'titular': 'Carteras personalizadas',
      'texto': 'Arma tu cartera a tu estilo.',
      'cta': 'LEARN_MORE',
    },
  ],
  'listo': false,
  'faltan': ['Sube una foto del negocio o producto', 'Define el destino (WhatsApp o web)'],
  'ia_disponible': true,
  'ia_candidatas': [
    {'id': 'a', 'url': 'https://x.test/a.jpg', 'puntaje': 8, 'problemas': <String>[]},
    {'id': 'b', 'url': 'https://x.test/b.jpg', 'puntaje': 6, 'problemas': <String>[]},
  ],
});

final _uso = Usage.fromJson({
  'totales': {
    'solicitudes': 12345,
    'tokens_entrada': 1234567,
    'tokens_salida': 765432,
    'costo_usd': 12.3456,
    'costo_pen': 46.3,
    'latencia_p95': 16679,
    'errores': 12,
    'respaldos': 3,
    'desde_cache': 45,
    'optimizaciones': 123,
    'lanzamientos': 45,
  },
  'por_dia': [
    for (var i = 1; i <= 30; i++)
      {
        'fecha': '2026-11-${i.toString().padLeft(2, '0')}',
        'solicitudes': i * 3,
        'tokens': i * 1000,
        'costo_usd': 0.01,
      },
  ],
  'por_modelo': [
    {
      'model': 'gemini-3.5-flash-lite',
      'status': 'OK',
      'solicitudes': 120,
      'tokens_entrada': 120000,
      'tokens_salida': 9000,
      'costo_usd': 0.0456,
    },
  ],
});

final _org = Organization.fromJson({
  'id': 'o1',
  'nombre': 'Pollería Don Pepe y Familia — Los Olivos',
  'industria': 'restaurante',
  'moneda': 'PEN',
  'rol': 'OWNER',
  'whatsapp': '51987654321',
});

final _planReal = Plan.fromJson({
  'id': 'p2',
  'nombre': 'Campaña de Navidad para la pollería del barrio con delivery a domicilio',
  'objetivo': 'CONVERSIONES',
  'presupuesto_total': 1234.56,
  'presupuesto_asignado': 1234.56,
  'presupuesto_disponible': 0,
  'moneda': 'PEN',
  'fecha_inicio': '2026-12-01',
  'fecha_fin': '2026-12-24',
  'estado': 'OPTIMIZADO',
  'total_canales': 3,
  'descripcion_negocio':
      'Pollería familiar con delivery en Los Olivos, más de 10 años en el barrio',
  'canales': [
    for (final c in ['FACEBOOK', 'INSTAGRAM', 'WHATSAPP'])
      {
        'id': c,
        'tipo_canal': c,
        'objetivo': 'CONVERSIONES',
        'budget_type': 'LIFETIME',
        'presupuesto_asignado': 411.52,
        'alcance_estimado': 123456,
      },
  ],
  'ultima_optimizacion': {
    'modo': 'APLICAR',
    'algoritmo': 'reglas_v1',
    'explicacion':
        'Distribución inicial por reglas para el rubro restaurante: INSTAGRAM 45 %, FACEBOOK '
        '35 %, WHATSAPP 20 %. Cada canal conserva al menos el mínimo diario de Meta.',
    'asignaciones': [
      for (final c in ['FACEBOOK', 'INSTAGRAM', 'WHATSAPP'])
        {
          'tipo_canal': c,
          'antes': 100,
          'despues': 411.52,
          'porcentaje': 33.3,
          'alcance_estimado': 123456,
        },
    ],
  },
});

final _me = Me.fromJson({
  'id': 'u1',
  'email': 'equipo@adaptads.test',
  'organizaciones': [
    {
      'id': 'o1',
      'nombre': 'Pollería Don Pepe y Familia — Los Olivos',
      'industria': 'restaurante',
      'moneda': 'PEN',
      'rol': 'OWNER',
    },
  ],
});

final Map<String, dynamic> _estructura = {
  'lanzado': true,
  'simulado': false,
  'ads_manager_url':
      'https://adsmanager.facebook.com/adsmanager/manage/campaigns?act=3665751673722606'
      '&selected_campaign_ids=120252527214040604',
  'avisos': ['El canal WhatsApp antiguo no se publica (WhatsApp es el destino).'],
  'campanas': [
    for (final c in ['FACEBOOK', 'INSTAGRAM'])
      {
        'tipo_canal': c,
        'nombre': 'AdaptAds · Más ventas — Pollería Don Pepe y Familia — Los Olivos · $c',
        'objetivo_texto': 'Tráfico (clics al enlace)',
        'meta_id': '120252527214040604',
        'estado': 'PENDING_REVIEW',
        'error': null,
        'conjunto': {
          'nombre': 'AdaptAds · Más ventas — Pollería Don Pepe y Familia · $c · ad set',
          'meta_id': '120252527214610604',
          'estado': 'PAUSED',
          'presupuesto': {'tipo': 'TOTAL', 'monto': '1234.56', 'moneda': 'PEN'},
          'inicio': '2026-12-01T05:00:00+00:00',
          'fin': '2026-12-25T04:59:00+00:00',
          'optimizacion_texto': 'Conseguir clics en el enlace',
          'cobro': 'Por impresiones (puja de menor costo, sin tope por resultado)',
          'audiencia': {
            'ubicaciones': ['Los Olivos', 'San Martín de Porres', 'Independencia'],
            'pais': null,
            'edad_min': 22,
            'edad_max': 45,
            'intereses': ['Comida rápida', 'Pollo a la brasa', 'Restaurantes familiares'],
            'audiencia_estimada': 165000,
            'ampliacion_automatica': false,
          },
          'ubicaciones_anuncio': ['Instagram · Feed', 'Instagram · Stories'],
        },
        'anuncios': [
          for (var v = 1; v <= 2; v++)
            {
              'variante': v,
              'meta_id': '12025270116566060$v',
              'estado': 'PENDING_REVIEW',
              'texto':
                  '¿Antojo de pollo a la brasa? En Los Olivos lo preparamos al carbón como en '
                  'casa. Pide hoy y recíbelo calientito en tu puerta en 30 minutos.',
              'titular': 'Pollo a la brasa en Los Olivos',
              'descripcion': 'Delivery en 30 minutos',
              'cta_texto': 'Más información',
              'destino':
                  'https://adaptads-landings.adaptads.workers.dev/polleria-don-pepe-ventas-ab12'
                  '?utm_source=meta&utm_medium=paid&utm_content=$c-v$v',
              'imagen_url': null,
            },
        ],
      },
  ],
};

List<Override> get _overrides => [
  structureProvider('p2').overrideWith((ref) async => _estructura),
  // Cliente de la API sin Supabase (las pantallas lo crean al dibujarse; aquí no se llama).
  apiProvider.overrideWithValue(
    AdaptadsApi(baseUrl: 'http://localhost', accessToken: () => null, organizationId: () => null),
  ),
  meProvider.overrideWith((ref) async => _me),
  plansProvider.overrideWith((ref) async => [_plan, _planReal]),
  industriesProvider.overrideWith(
    (ref) async => [
      Industry('generica', 'Genérico'),
      Industry('restaurante', 'Restaurantes y comida a domicilio'),
    ],
  ),
  planProvider('p2').overrideWith((ref) async => _planReal),
  latestProposalProvider('p2').overrideWith((ref) async => null),
  creativesProvider('p2').overrideWith((ref) async => _creativos),
  leadsProvider('p2').overrideWith((ref) async => <LeadInfo>[]),
  planProvider('p1').overrideWith((ref) async => _plan),
  for (final id in ['p1', 'p2'])
    metaStatusProvider(id).overrideWith(
      (ref) async => MetaStatus.fromJson({
        'plan_estado': 'LANZADO',
        'lanzamiento': {'estado': 'DONE', 'error': null},
        'campanas': [
          {
            'tipo_canal': 'INSTAGRAM',
            'estado': 'ERROR',
            'error':
                'Meta 100/2446885: El número de WhatsApp conectado a tu página de Facebook es '
                'una cuenta personal. Instala WhatsApp Business con ese número.',
          },
        ],
      }),
    ),
  resultsProvider('p1').overrideWith((ref) async => _resultados),
  decisionsProvider('p1').overrideWith((ref) async => _decisiones),
  leadsProvider('p1').overrideWith(
    (ref) async => [
      LeadInfo(
        nombre: 'Ana María Rodríguez de la Cruz',
        telefono: '987654321',
        creado: DateTime(2026, 11, 24, 10, 30),
        mensaje: 'Quisiera saber si hacen envíos a Comas los fines de semana',
        anuncio: 'INSTAGRAM-v2',
      ),
    ],
  ),
  creativesProvider('p1').overrideWith((ref) async => _creativos),
  usageProvider.overrideWith((ref) async => _uso),
  currentOrgProvider.overrideWithValue(_org),
];

Future<void> _pump(WidgetTester tester, Widget child, Size size, double escala) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      overrides: _overrides,
      child: MaterialApp(
        builder: (context, w) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(escala)),
          child: w!,
        ),
        home: child,
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Widget _enLista(Widget w) => Scaffold(
  body: ListView(padding: const EdgeInsets.all(12), children: [w]),
);

void main() {
  setUpAll(() async {
    await initializeDateFormatting('es');
  });

  final pantallas = <String, Widget Function()>{
    'resultados (demo)': () => _enLista(ResultsCard(plan: _plan)),
    'decisiones del agente': () => _enLista(DecisionsCard(plan: _plan)),
    'contactos': () => _enLista(LeadsCard(plan: _plan)),
    'anuncios con imágenes IA': () => _enLista(AdsCard(plan: _plan)),
    'uso y consumo': () => const UsagePage(),
    'mi negocio': () => const BusinessSettingsPage(),
    'nuevo plan': () => const PlanFormPage(),
    'lista de planes': () => const PlansPage(),
    'detalle del plan': () => const PlanDetailPage(planId: 'p2'),
    'detalle de la demo': () => const PlanDetailPage(planId: 'p1'),
    'asistente': () => const InterviewPage(),
    'alta del negocio': () => const OnboardingPage(),
    'estructura de la campaña': () => const CampaignStructurePage(planId: 'p2'),
  };

  for (final MapEntry(key: nombre, value: build) in pantallas.entries) {
    for (final size in _sizes) {
      for (final escala in _escalas) {
        testWidgets('$nombre sin desbordes · ${size.width.toInt()}×${size.height.toInt()} · '
            'texto ${escala}x', (tester) async {
          await _pump(tester, build(), size, escala);
          expect(tester.takeException(), isNull);
        });
      }
    }
  }
}
