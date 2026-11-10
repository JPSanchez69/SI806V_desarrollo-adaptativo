import 'package:dio/dio.dart';

import 'models.dart';

/// Error de la API con el contrato de docs/03 (error, message, rule, details).
class ApiException implements Exception {
  ApiException(this.status, this.code, this.message, {this.rule});

  factory ApiException.fromDio(DioException e) {
    final res = e.response;
    if (res == null) {
      return ApiException(0, 'NETWORK', 'Sin conexión con el servidor. Revisa tu internet.');
    }
    final data = res.data is Map<String, dynamic> ? res.data as Map<String, dynamic> : const {};
    final details = (data['details'] as List?)?.map((d) => '${d['field']}: ${d['msg']}').join('\n');
    final msg = (data['message'] as String?) ?? details ?? _byStatus(res.statusCode ?? 0);
    return ApiException(
      res.statusCode ?? 0,
      (data['error'] as String?) ?? 'HTTP_ERROR',
      msg,
      rule: data['rule'] as String?,
    );
  }

  static String _byStatus(int s) => switch (s) {
    400 => 'Datos inválidos',
    401 => 'Tu sesión expiró; vuelve a ingresar',
    403 => 'No tienes permiso para esta acción',
    404 => 'No encontrado',
    409 => 'La operación no es válida en el estado actual',
    422 => 'Regla de negocio no cumplida',
    _ => 'Error del servidor ($s)',
  };

  final int status;
  final String code;
  final String message;
  final String? rule;

  @override
  String toString() => message;
}

/// Cliente de la API propia de AdaptAds.
class AdaptadsApi {
  AdaptadsApi({
    required String baseUrl,
    required String? Function() accessToken,
    required String? Function() organizationId,
    Dio? dio,
  }) : _dio =
           dio ??
           Dio(
             BaseOptions(
               baseUrl: baseUrl,
               connectTimeout: const Duration(seconds: 20),
               receiveTimeout: const Duration(seconds: 40),
             ),
           ) {
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) {
          final token = accessToken();
          if (token != null) options.headers['Authorization'] = 'Bearer $token';
          final org = organizationId();
          if (org != null) options.headers['X-Organization-Id'] = org;
          handler.next(options);
        },
      ),
    );
  }

  final Dio _dio;

  Future<T> _call<T>(Future<Response<dynamic>> Function() req, T Function(dynamic) parse) async {
    try {
      final res = await req();
      return parse(res.data);
    } on DioException catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Map<String, dynamic> _m(dynamic d) => d as Map<String, dynamic>;

  // ---- Perfil y organizaciones ----
  Future<Me> me() => _call(() => _dio.get('/api/v1/me'), (d) => Me.fromJson(_m(d)));

  Future<List<Industry>> industries() => _call(
    () => _dio.get('/api/v1/industrias'),
    (d) => (d as List).map((i) => Industry.fromJson(_m(i))).toList(),
  );

  Future<Organization> createOrganization(Map<String, dynamic> body) => _call(
    () => _dio.post('/api/v1/organizaciones', data: body),
    (d) => Organization.fromJson(_m(d)),
  );

  // ---- Planes ----
  Future<List<Plan>> plans() => _call(
    () => _dio.get('/api/v1/planes', queryParameters: {'size': 100}),
    (d) => (_m(d)['items'] as List).map((p) => Plan.fromJson(_m(p))).toList(),
  );

  Future<Plan> plan(String id) =>
      _call(() => _dio.get('/api/v1/planes/$id'), (d) => Plan.fromJson(_m(d)));

  Future<Plan> createPlan(Map<String, dynamic> body) =>
      _call(() => _dio.post('/api/v1/planes', data: body), (d) => Plan.fromJson(_m(d)));

  Future<Plan> updatePlan(String id, Map<String, dynamic> body) =>
      _call(() => _dio.put('/api/v1/planes/$id', data: body), (d) => Plan.fromJson(_m(d)));

  Future<void> deletePlan(String id) => _call(() => _dio.delete('/api/v1/planes/$id'), (_) {});

  // ---- Canales ----
  Future<void> addChannel(String planId, Map<String, dynamic> body) =>
      _call(() => _dio.post('/api/v1/planes/$planId/canales', data: body), (_) {});

  Future<void> updateChannel(String planId, String channelId, Map<String, dynamic> body) =>
      _call(() => _dio.put('/api/v1/planes/$planId/canales/$channelId', data: body), (_) {});

  Future<void> deleteChannel(String planId, String channelId) =>
      _call(() => _dio.delete('/api/v1/planes/$planId/canales/$channelId'), (_) {});

  // ---- Optimización y Meta ----
  Future<Optimization> optimize(String planId, {required bool aplicar}) => _call(
    () => _dio.post(
      '/api/v1/planes/$planId/optimizar-presupuesto',
      data: {'modo': aplicar ? 'APLICAR' : 'SIMULACION'},
    ),
    (d) => Optimization.fromJson(_m(_m(d)['optimizacion'])),
  );

  Future<void> launch(String planId) =>
      _call(() => _dio.post('/api/v1/planes/$planId/lanzar'), (_) {});

  Future<MetaStatus> metaStatus(String planId) =>
      _call(() => _dio.get('/api/v1/planes/$planId/meta'), (d) => MetaStatus.fromJson(_m(d)));
}
