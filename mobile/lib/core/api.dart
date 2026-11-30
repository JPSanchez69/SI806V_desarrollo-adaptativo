import 'dart:async';
import 'dart:io';

import 'package:dio/dio.dart';

import 'models.dart';
import 'models_adaptive.dart';
import 'models_agent.dart';
import 'models_ai.dart';

/// Error de la API con el contrato de docs/03 (error, message, rule, details).
class ApiException implements Exception {
  ApiException(this.status, this.code, this.message, {this.rule});

  factory ApiException.fromDio(DioException e) {
    final res = e.response;
    final isNetwork =
        e.type != DioExceptionType.unknown ||
        e.error is SocketException ||
        e.error is HttpException;
    if (res == null && !isNetwork) {
      // Fallo dentro de la app antes de enviar el request: no culpar a la red.
      return ApiException(0, 'CLIENT_ERROR', 'Error inesperado en la app: ${e.error ?? e.message}');
    }
    if (res == null) {
      return ApiException(
        0,
        'NETWORK',
        'No pudimos conectar con el servidor. Revisa tu internet e inténtalo de nuevo.',
      );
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
    503 => 'El servidor está despertando; inténtalo en unos segundos',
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
        onError: (error, handler) async {
          // Cloud Run escala a cero: el primer request puede caer mientras el contenedor
          // arranca. Se reintentan solo lecturas (GET), con backoff, ante red/timeout/503.
          final opts = error.requestOptions;
          final attempt = (opts.extra['retry'] as int?) ?? 0;
          if (opts.method == 'GET' && attempt < retryDelays.length && isRetryable(error)) {
            await Future<void>.delayed(retryDelays[attempt]);
            opts.extra['retry'] = attempt + 1;
            try {
              return handler.resolve(await _dio.fetch<dynamic>(opts));
            } on DioException catch (e) {
              return handler.next(e);
            }
          }
          handler.next(error);
        },
      ),
    );
  }

  static const retryDelays = [Duration(seconds: 1), Duration(seconds: 3)];

  static bool isRetryable(DioException e) =>
      e.type == DioExceptionType.connectionTimeout ||
      e.type == DioExceptionType.connectionError ||
      e.type == DioExceptionType.receiveTimeout ||
      e.response?.statusCode == 503;

  /// Despierta el contenedor de Cloud Run sin bloquear (se llama al abrir la app).
  static Future<void> warmUp(String baseUrl) async {
    try {
      await Dio(
        BaseOptions(
          baseUrl: baseUrl,
          connectTimeout: const Duration(seconds: 30),
          receiveTimeout: const Duration(seconds: 30),
        ),
      ).get<dynamic>('/health');
    } catch (_) {
      // Silencioso: si falla, los reintentos de los requests reales se encargan.
    }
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

  /// Editar datos del negocio (incluye el número de WhatsApp Business).
  Future<Organization> updateOrganization(Organization o, {String? whatsapp}) => _call(
    () => _dio.put<dynamic>(
      '/api/v1/organizaciones/${o.id}',
      data: {
        'nombre': o.nombre,
        'industria': o.industria ?? 'generica',
        'moneda': o.moneda,
        'zona_horaria': o.zonaHoraria,
        'whatsapp': whatsapp,
      },
    ),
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

  Future<ActivationSummary> activationSummary(String planId) => _call(
    () => _dio.get<dynamic>('/api/v1/planes/$planId/activacion'),
    (d) => ActivationSummary.fromJson(_m(d)),
  );

  /// Activa en Meta (gasto real). `monto` debe ser el gasto máximo que el usuario confirmó.
  Future<void> activate(String planId, {required double monto}) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/planes/$planId/activar',
      data: {'confirmar_monto': monto.toStringAsFixed(2)},
    ),
    (_) {},
  );

  Future<void> pause(String planId) =>
      _call(() => _dio.post<dynamic>('/api/v1/planes/$planId/pausar'), (_) {});

  // ---- Ciclo adaptativo: resultados, decisiones y demo ----
  Future<PlanResults> results(String planId) => _call(
    () => _dio.get<dynamic>('/api/v1/planes/$planId/resultados'),
    (d) => PlanResults.fromJson(_m(d)),
  );

  Future<List<AgentDecision>> decisions(String planId) => _call(
    () => _dio.get<dynamic>('/api/v1/planes/$planId/decisiones'),
    (d) => (d as List).map((x) => AgentDecision.fromJson(_m(x))).toList(),
  );

  /// Crea (o devuelve) la campaña de demostración simulada de la organización.
  Future<Plan> createDemo() => _call(
    () => _dio.post<dynamic>('/api/v1/planes/demo', options: _slow),
    (d) => Plan.fromJson(_m(d)),
  );

  // ---- Landings y contactos ----
  /// Genera (o republica) la landing de la intención del plan y la deja como destino.
  Future<LandingInfo> publishLanding(String planId) => _call(
    () => _dio.post<dynamic>('/api/v1/planes/$planId/landing', options: _slow),
    (d) => LandingInfo.fromJson(_m(d)),
  );

  Future<List<LeadInfo>> leads(String planId) => _call(
    () => _dio.get<dynamic>('/api/v1/planes/$planId/leads'),
    (d) => (d as List).map((x) => LeadInfo.fromJson(_m(x))).toList(),
  );

  // ---- Anuncios: foto, destino y vista previa ----
  Future<CreativesPreview> creatives(String planId) => _call(
    () => _dio.get<dynamic>('/api/v1/planes/$planId/creativos'),
    (d) => CreativesPreview.fromJson(_m(d)),
  );

  Future<CreativesPreview> uploadAdImage(
    String planId, {
    required List<int> bytes,
    required String filename,
  }) {
    final lower = filename.toLowerCase();
    final mime = lower.endsWith('.png') ? 'png' : 'jpeg';
    final form = FormData.fromMap({
      'imagen': MultipartFile.fromBytes(
        bytes,
        filename: filename,
        contentType: DioMediaType('image', mime),
      ),
    });
    return _call(
      () => _dio.post<dynamic>(
        '/api/v1/planes/$planId/creativos/imagen',
        data: form,
        options: Options(receiveTimeout: const Duration(seconds: 90)),
      ),
      (d) => CreativesPreview.fromJson(_m(d)),
    );
  }

  /// Genera una imagen con IA (con autocrítica). Tarda unos segundos.
  Future<CreativesPreview> generateAdImage(String planId) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/planes/$planId/creativos/generar',
      options: Options(receiveTimeout: const Duration(seconds: 90)),
    ),
    (d) => CreativesPreview.fromJson(_m(d)),
  );

  Future<CreativesPreview> useAdImage(String planId, String candidateId) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/planes/$planId/creativos/ia/$candidateId/usar',
      options: Options(receiveTimeout: const Duration(seconds: 90)),
    ),
    (d) => CreativesPreview.fromJson(_m(d)),
  );

  Future<CreativesPreview> setAdDestination(String planId, {required String tipo, String? url}) =>
      _call(
        () => _dio.put<dynamic>(
          '/api/v1/planes/$planId/creativos/destino',
          data: {'tipo': tipo, 'url': ?url},
        ),
        (d) => CreativesPreview.fromJson(_m(d)),
      );

  // ---- Agente: entrevista y diagnóstico ----
  static final _slow = Options(receiveTimeout: const Duration(seconds: 60));

  Future<AgentSessionState> startInterview(String mensaje, {String? planId}) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/agente/sesiones',
      data: {'mensaje': mensaje, 'plan_id': ?planId},
      options: _slow,
    ),
    (d) => AgentSessionState.fromJson(_m(d)),
  );

  Future<AgentSessionState> answerInterview(
    String sessionId, {
    required String preguntaId,
    Object? valor,
    String? texto,
  }) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/agente/sesiones/$sessionId/respuestas',
      data: {'pregunta_id': preguntaId, 'valor': ?valor, 'texto': ?texto},
      options: _slow,
    ),
    (d) => AgentSessionState.fromJson(_m(d)),
  );

  /// El agente crea el plan COMPLETO (propuesta aplicada y optimizado). Tarda ~20–40 s.
  Future<PlanFromSession> createPlanFromSession(String sessionId) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/agente/sesiones/$sessionId/crear-plan',
      options: Options(receiveTimeout: const Duration(seconds: 120)),
    ),
    (d) => PlanFromSession.fromJson(_m(d)),
  );

  Future<AgentSessionState> finishInterview(String sessionId) => _call(
    () => _dio.post<dynamic>('/api/v1/agente/sesiones/$sessionId/finalizar', options: _slow),
    (d) => AgentSessionState.fromJson(_m(d)),
  );

  // ---- Asistente IA y uso ----
  Future<Proposal> propose(String planId) => _call(
    () => _dio.post<dynamic>(
      '/api/v1/planes/$planId/propuesta',
      options: Options(receiveTimeout: const Duration(seconds: 60)),
    ),
    (d) => Proposal.fromJson(_m(d)),
  );

  Future<Proposal?> latestProposal(String planId) async {
    try {
      return await _call(
        () => _dio.get<dynamic>('/api/v1/planes/$planId/propuesta'),
        (d) => Proposal.fromJson(_m(d)),
      );
    } on ApiException catch (e) {
      if (e.status == 404) return null;
      rethrow;
    }
  }

  Future<Plan> applyProposal(String planId, String proposalId) => _call(
    () => _dio.post<dynamic>('/api/v1/planes/$planId/propuesta/$proposalId/aplicar'),
    (d) => Plan.fromJson(_m(d)),
  );

  Future<Usage> usage({required DateTime desde, required DateTime hasta}) => _call(
    () => _dio.get<dynamic>(
      '/api/v1/uso',
      queryParameters: {
        'desde': desde.toIso8601String().substring(0, 10),
        'hasta': hasta.toIso8601String().substring(0, 10),
      },
    ),
    (d) => Usage.fromJson(_m(d)),
  );

  /// Campaña → conjunto de anuncios → anuncios, para revisar (antes y después de lanzar).
  Future<Map<String, dynamic>> structure(String planId) =>
      _call(() => _dio.get<dynamic>('/api/v1/planes/$planId/estructura'), (d) => _m(d));

  Future<MetaStatus> metaStatus(String planId) =>
      _call(() => _dio.get('/api/v1/planes/$planId/meta'), (d) => MetaStatus.fromJson(_m(d)));
}
