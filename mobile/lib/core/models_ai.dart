// Modelos del asistente IA y del dashboard de uso (contrato de la API).

double _d(Object? v) => ((v as num?) ?? 0).toDouble();

class ProposedChannel {
  ProposedChannel({
    required this.tipoCanal,
    required this.objetivo,
    required this.porcentaje,
    required this.justificacion,
    required this.textos,
  });

  factory ProposedChannel.fromJson(Map<String, dynamic> j) => ProposedChannel(
    tipoCanal: j['tipo_canal'] as String,
    objetivo: j['objetivo'] as String,
    porcentaje: _d(j['porcentaje']),
    justificacion: j['justificacion'] as String,
    textos: (j['textos'] as List).cast<String>(),
  );

  final String tipoCanal;
  final String objetivo;
  final double porcentaje;
  final String justificacion;
  final List<String> textos;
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
