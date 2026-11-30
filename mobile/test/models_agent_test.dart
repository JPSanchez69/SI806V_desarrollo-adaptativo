import 'package:adaptads/core/models_agent.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Sesión en entrevista con pregunta de opciones', () {
    final s = AgentSessionState.fromJson({
      'id': 's1',
      'estado': 'DESCUBRIR',
      'plan_id': null,
      'mensajes': [
        {'rol': 'usuario', 'texto': 'quiero hacerme conocido', 'fecha': 'x'},
        {'rol': 'agente', 'texto': '¿Cómo atiendes?', 'tipo': 'pregunta', 'pregunta_id': 'atiende'},
      ],
      'pregunta': {
        'id': 'atiende',
        'texto': '¿Cómo atiendes?',
        'tipo': 'opcion',
        'opciones': ['LOCAL', 'DELIVERY'],
      },
      'diagnostico': null,
      'completitud': 0.42,
      'preguntas_hechas': 1,
    });
    expect(s.diagnosticado, isFalse);
    expect(s.pregunta!.opciones, ['LOCAL', 'DELIVERY']);
    expect(s.mensajes.last.esAgente, isTrue);
  });

  test('Diagnóstico con embudo', () {
    final s = AgentSessionState.fromJson({
      'id': 's1',
      'estado': 'DIAGNOSTICADO',
      'mensajes': <Object>[],
      'pregunta': null,
      'completitud': 0.8,
      'preguntas_hechas': 4,
      'diagnostico': {
        'etapa': 'NUEVO',
        'objetivo_marketing': 'RECONOCIMIENTO',
        'objetivo_plan': 'ALCANCE',
        'resumen': 'Primero que te conozcan.',
        'embudo': [
          {
            'fase': 'DESCUBRIMIENTO',
            'objetivo': 'RECONOCIMIENTO',
            'porcentaje': 60,
            'por_que': 'a',
          },
          {'fase': 'CONVERSION', 'objetivo': 'MENSAJES', 'porcentaje': 40, 'por_que': 'b'},
        ],
        'canales_sugeridos': ['INSTAGRAM', 'WHATSAPP'],
        'presupuesto_minimo_diario_pen': 10,
        'riesgos': <Object>[],
        'siguientes_pasos': ['Crear el plan'],
        'origen': 'IA',
      },
    });
    final d = s.diagnostico!;
    expect(s.diagnosticado, isTrue);
    expect(d.objetivoPlan, 'ALCANCE');
    expect(d.embudo.first.porcentaje, 60.0);
    expect(etapas[d.etapa], 'Negocio nuevo');
  });

  test('plan creado por el asistente con supuestos', () {
    final r = PlanFromSession.fromJson({
      'plan': {
        'id': 'p1',
        'nombre': 'Más ventas — Pollería',
        'objetivo': 'CONVERSIONES',
        'presupuesto_total': 140,
        'presupuesto_asignado': 140,
        'presupuesto_disponible': 0,
        'moneda': 'PEN',
        'fecha_inicio': '2026-12-01',
        'fecha_fin': '2026-12-14',
        'estado': 'OPTIMIZADO',
        'total_canales': 2,
      },
      'supuestos': ['Duración: 14 días', 'Presupuesto: S/ 140'],
      'pendientes': <String>[],
      'nuevo': true,
    });
    expect(r.plan.estado, 'OPTIMIZADO');
    expect(r.supuestos, hasLength(2));
  });
}
