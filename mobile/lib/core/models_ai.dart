// Modelos del asistente IA y del dashboard de uso (contrato de la API).

double _d(Object? v) => ((v as num?) ?? 0).toDouble();

class ProposedChannel {
  ProposedChannel({
    required this.tipoCanal,
    required this.objetivo,
    required this.porcentaje,
    required this.justificacion,
    required this.textos,
    this.titular = '',
  });

  factory ProposedChannel.fromJson(Map<String, dynamic> j) => ProposedChannel(
    tipoCanal: j['tipo_canal'] as String,
    objetivo: j['objetivo'] as String,
    porcentaje: _d(j['porcentaje']),
    justificacion: j['justificacion'] as String,
    textos: (j['textos'] as List).cast<String>(),
    titular: (j['titular'] as String?) ?? '',
  );

  final String tipoCanal;
  final String objetivo;
  final double porcentaje;
  final String justificacion;
  final List<String> textos;
  final String titular;
}

class Proposal {
  Proposal({
    required this.id,
    required this.origen,
    required this.modelo,
    required this.resumen,
    required this.canales,
    required this.edadMin,
    required this.edadMax,
    required this.ubicaciones,
    required this.intereses,
    required this.recomendaciones,
    this.ubicacionesMeta = const [],
    this.interesesMeta = const [],
    this.puntaje,
    this.aprobada,
    this.audienciaMax,
    this.aplicada,
  });

  factory Proposal.fromJson(Map<String, dynamic> j) {
    final p = j['propuesta'] as Map<String, dynamic>;
    final pub = p['publico'] as Map<String, dynamic>;
    return Proposal(
      id: j['id'] as String,
      origen: j['origen'] as String,
      modelo: j['modelo'] as String,
      aplicada: j['aplicada'] == null ? null : DateTime.parse(j['aplicada'] as String),
      resumen: p['resumen'] as String,
      canales: (p['canales'] as List)
          .map((c) => ProposedChannel.fromJson(c as Map<String, dynamic>))
          .toList(),
      edadMin: pub['edad_min'] as int,
      edadMax: pub['edad_max'] as int,
      ubicaciones: (pub['ubicaciones'] as List).cast<String>(),
      intereses: ((pub['intereses'] as List?) ?? const []).cast<String>(),
      recomendaciones: ((p['recomendaciones'] as List?) ?? const []).cast<String>(),
      ubicacionesMeta: ((pub['meta_ubicaciones'] as List?) ?? const [])
          .map((u) => (u as Map<String, dynamic>)['name'] as String)
          .toList(),
      interesesMeta: ((pub['meta_intereses'] as List?) ?? const [])
          .map((i) => (i as Map<String, dynamic>)['name'] as String)
          .toList(),
      puntaje: ((p['calidad'] as Map<String, dynamic>?)?['puntaje'] as num?)?.toDouble(),
      aprobada: (p['calidad'] as Map<String, dynamic>?)?['aprobada'] as bool?,
      audienciaMax: ((pub['audiencia_estimada'] as Map<String, dynamic>?)?['audiencia_max'] as num?)
          ?.toInt(),
    );
  }

  final String id;
  final String origen; // IA | PLANTILLA
  final String modelo;
  final DateTime? aplicada;
  final String resumen;
  final List<ProposedChannel> canales;
  final int edadMin;
  final int edadMax;
  final List<String> ubicaciones;
  final List<String> intereses;
  final List<String> recomendaciones;
  final List<String> ubicacionesMeta; // segmentación real de Meta
  final List<String> interesesMeta;
  final double? puntaje; // autocrítica 0-10
  final bool? aprobada;
  final int? audienciaMax;

  bool get esIA => origen == 'IA';
}

class UsageDay {
  UsageDay(this.fecha, this.solicitudes, this.tokens, this.costoUsd);

  factory UsageDay.fromJson(Map<String, dynamic> j) => UsageDay(
    DateTime.parse(j['fecha'] as String),
    ((j['solicitudes'] as num?) ?? 0).toInt(),
    ((j['tokens'] as num?) ?? 0).toInt(),
    _d(j['costo_usd']),
  );

  final DateTime fecha;
  final int solicitudes;
  final int tokens;
  final double costoUsd;
}

class UsageModelRow {
  UsageModelRow(this.modelo, this.estado, this.solicitudes, this.tokens, this.costoUsd);

  factory UsageModelRow.fromJson(Map<String, dynamic> j) => UsageModelRow(
    j['model'] as String,
    j['status'] as String,
    ((j['solicitudes'] as num?) ?? 0).toInt(),
    (((j['tokens_entrada'] as num?) ?? 0) + ((j['tokens_salida'] as num?) ?? 0)).toInt(),
    _d(j['costo_usd']),
  );

  final String modelo;
  final String estado;
  final int solicitudes;
  final int tokens;
  final double costoUsd;
}

class Usage {
  Usage({required this.totales, required this.porDia, required this.porModelo});

  factory Usage.fromJson(Map<String, dynamic> j) => Usage(
    totales: j['totales'] as Map<String, dynamic>,
    porDia: (j['por_dia'] as List)
        .map((d) => UsageDay.fromJson(d as Map<String, dynamic>))
        .toList(),
    porModelo: (j['por_modelo'] as List)
        .map((d) => UsageModelRow.fromJson(d as Map<String, dynamic>))
        .toList(),
  );

  final Map<String, dynamic> totales;
  final List<UsageDay> porDia;
  final List<UsageModelRow> porModelo;

  num _n(String k) => (totales[k] as num?) ?? 0;
  int get solicitudes => _n('solicitudes').toInt();
  int get tokensEntrada => _n('tokens_entrada').toInt();
  int get tokensSalida => _n('tokens_salida').toInt();
  double get costoUsd => _n('costo_usd').toDouble();
  double get costoPen => _n('costo_pen').toDouble();
  double? get latenciaP95 => (totales['latencia_p95'] as num?)?.toDouble();
  int get errores => _n('errores').toInt();
  int get respaldos => _n('respaldos').toInt();
  int get desdeCache => _n('desde_cache').toInt();
  int get optimizaciones => _n('optimizaciones').toInt();
  int get lanzamientos => _n('lanzamientos').toInt();
}

// ---------------- Anuncios (creativos) ----------------

class AdVariant {
  AdVariant(
    this.tipoCanal,
    this.variante,
    this.titular,
    this.texto,
    this.cta, {
    this.descripcion = '',
  });

  factory AdVariant.fromJson(Map<String, dynamic> j) => AdVariant(
    j['tipo_canal'] as String,
    (j['variante'] as num).toInt(),
    (j['titular'] as String?) ?? '',
    j['texto'] as String,
    (j['cta'] as String?) ?? 'LEARN_MORE',
    descripcion: (j['descripcion'] as String?) ?? '',
  );

  final String tipoCanal;
  final int variante;
  final String titular;
  final String texto;
  final String cta;

  /// Línea bajo el titular (máx. 30 caracteres).
  final String descripcion;
}

class CreativesPreview {
  CreativesPreview({
    required this.tieneImagen,
    required this.destinoTipo,
    required this.anuncios,
    required this.listo,
    required this.faltan,
    required this.pagina,
    this.imagenUrl,
    this.destinoUrl,
    this.iaDisponible = false,
    this.iaCandidatas = const [],
  });

  factory CreativesPreview.fromJson(Map<String, dynamic> j) => CreativesPreview(
    imagenUrl: j['imagen_url'] as String?,
    tieneImagen: j['tiene_imagen'] as bool? ?? false,
    destinoTipo: (j['destino_tipo'] as String?) ?? 'WHATSAPP',
    destinoUrl: j['destino_url'] as String?,
    pagina: (j['pagina'] as String?) ?? '',
    anuncios: ((j['anuncios'] as List?) ?? const [])
        .map((a) => AdVariant.fromJson(a as Map<String, dynamic>))
        .toList(),
    listo: j['listo'] as bool? ?? false,
    faltan: ((j['faltan'] as List?) ?? const []).cast<String>(),
    iaDisponible: j['ia_disponible'] as bool? ?? false,
    iaCandidatas: ((j['ia_candidatas'] as List?) ?? const [])
        .map((x) => AiImageCandidate.fromJson(x as Map<String, dynamic>))
        .toList(),
  );

  final String? imagenUrl;
  final bool tieneImagen;
  final String destinoTipo;
  final String? destinoUrl;
  final String pagina;
  final List<AdVariant> anuncios;
  final bool listo;
  final List<String> faltan;
  final bool iaDisponible;
  final List<AiImageCandidate> iaCandidatas;
}

/// Imagen generada con IA y revisada por el crítico (0–10).
class AiImageCandidate {
  AiImageCandidate({required this.id, required this.url, this.puntaje, this.problemas = const []});

  factory AiImageCandidate.fromJson(Map<String, dynamic> j) => AiImageCandidate(
    id: j['id'] as String,
    url: j['url'] as String,
    puntaje: (j['puntaje'] as num?)?.toDouble(),
    problemas: ((j['problemas'] as List?) ?? const []).cast<String>(),
  );

  final String id;
  final String url;
  final double? puntaje;
  final List<String> problemas;
}

const ctaEtiquetas = {
  'LEARN_MORE': 'Más información',
  'SEND_MESSAGE': 'Enviar mensaje',
  'WHATSAPP_MESSAGE': 'Enviar WhatsApp',
  'ORDER_NOW': 'Pedir ahora',
  'CONTACT_US': 'Contáctanos',
  'SHOP_NOW': 'Comprar',
};
