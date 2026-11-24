import 'package:adaptads/core/api.dart';
import 'package:adaptads/core/models.dart';
import 'package:adaptads/shared/ui.dart';

import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Plan.fromJson (contrato de la API)', () {
    final json = {
      'id': 'p1',
      'nombre': 'Navidad',
      'objetivo': 'LEADS',
      'presupuesto_total': 600,
      'presupuesto_asignado': 599.99,
      'presupuesto_disponible': 0.01,
      'moneda': 'PEN',
      'fecha_inicio': '2026-12-01',
      'fecha_fin': '2026-12-24',
      'estado': 'OPTIMIZADO',
      'total_canales': 1,
      'created_at': '2026-11-10T07:00:00Z',
      'updated_at': '2026-11-10T07:00:00Z',
      'descripcion_negocio': null,
      'canales': [
        {
          'id': 'c1',
          'tipo_canal': 'INSTAGRAM',
          'objetivo': 'LEADS',
          'budget_type': 'LIFETIME',
          'presupuesto_asignado': 599.99,
          'alcance_estimado': 151514,
        },
      ],
      'ultima_optimizacion': {
        'id': 'o1',
        'modo': 'APLICAR',
        'algoritmo': 'reglas_v1',
        'explicacion': 'INSTAGRAM 100%',
        'created_at': '2026-11-10T07:00:00Z',
        'asignaciones': [
          {
            'tipo_canal': 'INSTAGRAM',
            'objetivo': 'LEADS',
            'antes': 100,
            'despues': 599.99,
            'porcentaje': 100.0,
            'alcance_estimado': 151514,
          },
        ],
      },
    };

    test('parsea montos enteros y decimales', () {
      final p = Plan.fromJson(json);
      expect(p.presupuestoTotal, 600.0);
      expect(p.canales.single.presupuestoAsignado, 599.99);
      expect(p.fechaFin, DateTime(2026, 12, 24));
      expect(p.ultimaOptimizacion!.asignaciones.single.despues, 599.99);
    });

    test('reglas de estado', () {
      final p = Plan.fromJson(json);
      expect(p.editable, isTrue);
      expect(p.lanzable, isTrue);
      final lanzado = Plan.fromJson({...json, 'estado': 'LANZADO'});
      expect(lanzado.editable, isFalse);
      expect(lanzado.lanzable, isFalse);
    });

    test('resumen sin canales (GET /planes)', () {
      final resumen = Map<String, dynamic>.of(json)
        ..remove('canales')
        ..remove('ultima_optimizacion');
      expect(Plan.fromJson(resumen).canales, isEmpty);
    });
  });

  test('MetaStatus detecta lanzamiento en curso', () {
    final s = MetaStatus.fromJson({
      'plan_estado': 'OPTIMIZADO',
      'lanzamiento': {'estado': 'DISPATCHED', 'intentos': 1, 'error': null, 'creado': 'x'},
      'campanas': [
        {'tipo_canal': 'FACEBOOK', 'estado': 'PAUSED', 'error': null},
      ],
    });
    expect(s.enCurso, isTrue);
    expect(s.campanas.single.estado, 'PAUSED');
  });

  group('ApiException.fromDio', () {
    DioException err(int status, Object data) => DioException(
      requestOptions: RequestOptions(path: '/x'),
      response: Response(
        requestOptions: RequestOptions(path: '/x'),
        statusCode: status,
        data: data,
      ),
    );

    test('regla de negocio 422', () {
      final e = ApiException.fromDio(
        err(422, {
          'error': 'BUSINESS_RULE',
          'rule': 'BUDGET_EXCEEDED',
          'message': 'La suma de canales supera el total',
        }),
      );
      expect(e.status, 422);
      expect(e.rule, 'BUDGET_EXCEEDED');
      expect(e.toString(), contains('supera'));
    });

    test('validación 400 con detalles', () {
      final e = ApiException.fromDio(
        err(400, {
          'error': 'VALIDATION_ERROR',
          'details': [
            {'field': 'nombre', 'msg': 'no puede estar vacío'},
          ],
        }),
      );
      expect(e.message, 'nombre: no puede estar vacío');
    });

    test('sin respuesta → error de red', () {
      final e = ApiException.fromDio(
        DioException(
          requestOptions: RequestOptions(path: '/x'),
          type: DioExceptionType.connectionError,
        ),
      );
      expect(e.code, 'NETWORK');
    });
  });

  test('formato de moneda en soles', () {
    expect(money(1234.5, 'PEN'), 'S/ 1,234.50');
    expect(money(10, 'USD'), r'US$ 10.00');
    expect(fmtInt(151514), '151,514');
  });

  group('Reintentos ante arranque en frío', () {
    DioException ex(DioExceptionType t, {int? status}) => DioException(
      requestOptions: RequestOptions(path: '/x'),
      type: t,
      response: status == null
          ? null
          : Response(
              requestOptions: RequestOptions(path: '/x'),
              statusCode: status,
            ),
    );

    test('reintenta timeouts, errores de conexión y 503', () {
      expect(AdaptadsApi.isRetryable(ex(DioExceptionType.connectionTimeout)), isTrue);
      expect(AdaptadsApi.isRetryable(ex(DioExceptionType.connectionError)), isTrue);
      expect(AdaptadsApi.isRetryable(ex(DioExceptionType.badResponse, status: 503)), isTrue);
    });

    test('no reintenta errores de negocio ni de auth', () {
      expect(AdaptadsApi.isRetryable(ex(DioExceptionType.badResponse, status: 422)), isFalse);
      expect(AdaptadsApi.isRetryable(ex(DioExceptionType.badResponse, status: 401)), isFalse);
    });

    test('503 sin mensaje explica que el servidor despierta', () {
      final e = ApiException.fromDio(ex(DioExceptionType.badResponse, status: 503));
      expect(e.message, contains('despertando'));
    });
  });

  test('un error interno no se muestra como "sin conexión"', () {
    final e = ApiException.fromDio(
      DioException(
        requestOptions: RequestOptions(path: '/x'),
        error: StateError('ciclo'),
      ),
    );
    expect(e.code, 'CLIENT_ERROR');
    final red = ApiException.fromDio(
      DioException(
        requestOptions: RequestOptions(path: '/x'),
        error: const SocketException('Failed host lookup'),
      ),
    );
    expect(red.code, 'NETWORK');
  });

  test('activar/pausar: estado en vuelo y resumen del gasto', () {
    final st = MetaStatus.fromJson({
      'plan_estado': 'LANZADO',
      'lanzamiento': {'estado': 'DONE', 'error': null},
      'cambio_estado': {'estado': 'DISPATCHED', 'error': null},
      'campanas': <dynamic>[],
    });
    expect(st.enCurso, isTrue);
    final s = ActivationSummary.fromJson({
      'plan_estado': 'LANZADO',
      'moneda': 'PEN',
      'dias': 10,
      'gasto_maximo': '150.00',
      'canales': [
        {'tipo_canal': 'FACEBOOK', 'gasto_maximo': '100.00'},
        {'tipo_canal': 'INSTAGRAM', 'gasto_maximo': '50.00'},
      ],
    });
    expect(s.gastoMaximo, 150);
    expect(s.canales['INSTAGRAM'], 50);
  });
}
