import 'dart:convert';
import 'dart:typed_data';

import 'package:adaptads/core/api.dart';
import 'package:adaptads/core/providers.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

/// Responde JSON fijo y registra los requests que realmente salieron.
class _FakeAdapter implements HttpClientAdapter {
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? _, Future<void>? _) async {
    requests.add(o);
    final body = switch (o.path) {
      '/api/v1/me' => {
        'id': 'u1',
        'email': 'a@b.c',
        'role': 'authenticated',
        'organizaciones': [
          {'id': 'o1', 'nombre': 'Org', 'industria': 'generica', 'moneda': 'PEN', 'rol': 'OWNER'},
        ],
      },
      _ => {'items': <Object>[], 'total': 0, 'page': 1, 'size': 100},
    };
    return ResponseBody.fromString(
      jsonEncode(body),
      200,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  test('GET /me sale realmente y luego se envía X-Organization-Id', () async {
    final adapter = _FakeAdapter();
    final container = ProviderContainer(
      retry: (_, _) => null,
      overrides: [
        // Mismo cableado que apiProvider, con un Dio de prueba.
        apiProvider.overrideWith((ref) {
          final dio = Dio(BaseOptions(baseUrl: 'http://test'))..httpClientAdapter = adapter;
          final holder = ref.watch(activeOrgHolderProvider);
          return AdaptadsApi(
            baseUrl: 'http://test',
            accessToken: () => 'tok',
            organizationId: () => holder.id,
            dio: dio,
          );
        }),
      ],
    );
    addTearDown(container.dispose);

    final me = await container.read(meProvider.future);
    expect(me.organizaciones.single.id, 'o1');
    expect(adapter.requests.map((r) => r.path), contains('/api/v1/me'));

    // Con la organización ya cargada, los siguientes requests llevan la cabecera.
    await container.read(plansProvider.future);
    final planes = adapter.requests.last;
    expect(planes.headers['X-Organization-Id'], 'o1');
    expect(planes.headers['Authorization'], 'Bearer tok');
  });
}
