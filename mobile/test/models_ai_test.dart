import 'package:adaptads/core/models_ai.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Proposal.fromJson (respuesta de POST /propuesta)', () {
    final p = Proposal.fromJson({
      'id': 'p1',
      'origen': 'IA',
      'modelo': 'gemini-2.5-flash-lite',
      'creada': '2026-11-11T01:00:00Z',
      'aplicada': null,
      'propuesta': {
        'resumen': 'Priorizar Instagram',
        'canales': [
          {
            'tipo_canal': 'INSTAGRAM',
            'objetivo': 'LEADS',
            'porcentaje': 60,
            'justificacion': 'Público joven',
            'textos': ['Pide hoy'],
          },
        ],
        'publico': {
          'edad_min': 20,
          'edad_max': 45,
          'ubicaciones': ['Lima'],
          'intereses': ['comida'],
        },
        'recomendaciones': ['Publicar de noche'],
      },
    });
    expect(p.esIA, isTrue);
    expect(p.canales.single.porcentaje, 60.0);
    expect(p.ubicaciones, ['Lima']);
    expect(p.aplicada, isNull);
  });

  test('Usage.fromJson tolera nulos (periodo sin uso)', () {
    final u = Usage.fromJson({
      'totales': {
        'solicitudes': 0,
        'tokens_entrada': 0,
        'tokens_salida': 0,
        'costo_usd': 0.0,
        'costo_pen': 0.0,
        'latencia_p50': null,
        'latencia_p95': null,
        'errores': 0,
        'respaldos': 0,
        'desde_cache': 0,
        'optimizaciones': 3,
        'lanzamientos': 1,
      },
      'por_dia': [
        {'fecha': '2026-11-10', 'solicitudes': 2, 'tokens': null, 'costo_usd': null},
      ],
      'por_modelo': [
        {
          'model': 'plantilla',
          'status': 'FALLBACK',
          'solicitudes': 1,
          'tokens_entrada': 0,
          'tokens_salida': 0,
          'costo_usd': 0,
        },
      ],
    });
    expect(u.latenciaP95, isNull);
    expect(u.optimizaciones, 3);
    expect(u.porDia.single.tokens, 0);
    expect(u.porModelo.single.estado, 'FALLBACK');
  });
}
