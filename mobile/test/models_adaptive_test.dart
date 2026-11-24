import 'package:adaptads/core/models.dart';
import 'package:adaptads/core/models_adaptive.dart';
import 'package:adaptads/core/providers.dart';
import 'package:adaptads/features/results/results_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

final _resultados = {
  'simulado': true,
  'dias': [
    {'fecha': '2026-11-10', 'impresiones': 3000, 'clics': 40, 'gasto': '30.00', 'resultados': 9},
    {'fecha': '2026-11-11', 'impresiones': 3100, 'clics': 42, 'gasto': '30.00', 'resultados': 12},
  ],
  'anuncios': [
    {
      'tipo_canal': 'FACEBOOK',
      'variante': 1,
      'impresiones': 6100,
      'clics': 82,
      'gasto': '60.00',
      'resultados': 21,
      'ctr': 0.0134,
      'costo_por_resultado': '2.86',
    },
  ],
  'totales': {
    'fecha': '2026-11-11',
    'impresiones': 6100,
    'clics': 82,
    'gasto': '60.00',
    'resultados': 21,
  },
  'prediccion': {
    'resultados_acumulados': 21,
    'resultados_esperados': 80,
    'rango': [70, 91],
    'costo_por_resultado': '2.86',
  },
};

void main() {
  test('resultados y predicción desde la API', () {
    final r = PlanResults.fromJson(_resultados);
    expect(r.simulado, isTrue);
    expect(r.dias, hasLength(2));
    expect(r.anuncios.single.costoPorResultado, 2.86);
    expect(r.prediccion!.esperados, 80);
    expect(r.prediccion!.maximo, 91);
  });

  test('decisión del agente', () {
    final d = AgentDecision.fromJson({
      'id': 'x',
      'tipo': 'PAUSAR_VARIANTE',
      'motivo': 'Fatiga del anuncio',
      'detalle': {'tipo_canal': 'INSTAGRAM', 'variante': 1},
      'aplicada': true,
      'simulada': true,
      'dia': '2026-11-21',
      'creada': '2026-11-21T10:00:00Z',
    });
    expect(decisionTitulos[d.tipo], 'Pausó un anuncio');
    expect(d.detalle['variante'], 1);
  });

  testWidgets('la tarjeta de resultados marca la simulación y muestra la predicción', (
    tester,
  ) async {
    final plan = Plan.fromJson({
      'id': 'p1',
      'nombre': 'Demo',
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
    expect(plan.esDemo, isTrue);
    expect(plan.lanzable, isFalse);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          resultsProvider('p1').overrideWith((ref) async => PlanResults.fromJson(_resultados)),
        ],
        child: MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(child: ResultsCard(plan: plan)),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Simulación'), findsOneWidget);
    expect(find.textContaining('unos 80 resultados'), findsOneWidget);
  });

  test('landing y contactos desde la API', () {
    final l = LandingInfo.fromJson({
      'id': 'x',
      'slug': 'polleria-leads-ab12',
      'url': 'https://adaptads-landings.adaptads.workers.dev/polleria-leads-ab12',
      'objetivo': 'LEADS',
      'version': 2,
      'estado': 'PUBLISHED',
      'formulario': true,
      'actualizada': '2026-11-24T04:00:00Z',
    });
    expect(l.formulario, isTrue);
    expect(l.url, endsWith('/polleria-leads-ab12'));
    final lead = LeadInfo.fromJson({
      'id': 'y',
      'nombre': 'Ana',
      'telefono': '987654321',
      'mensaje': null,
      'anuncio': 'INSTAGRAM-v1',
      'creado': '2026-11-24T04:00:00Z',
    });
    expect(lead.anuncio, 'INSTAGRAM-v1');
  });
}
