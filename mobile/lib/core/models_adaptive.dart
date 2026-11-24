/// Modelos del ciclo adaptativo: resultados por día/anuncio y decisiones del agente.
library;

double _n(Object? v) => v == null ? 0 : double.parse(v.toString());

class DailyResult {
  DailyResult({
    required this.fecha,
    required this.impresiones,
    required this.clics,
    required this.gasto,
    required this.resultados,
  });

  factory DailyResult.fromJson(Map<String, dynamic> j) => DailyResult(
    fecha: DateTime.parse(j['fecha'] as String),
    impresiones: (j['impresiones'] as num).toInt(),
    clics: (j['clics'] as num).toInt(),
    gasto: _n(j['gasto']),
    resultados: (j['resultados'] as num).toInt(),
  );

  final DateTime fecha;
  final int impresiones;
  final int clics;
  final double gasto;
  final int resultados;
}

class AdResult {
  AdResult({
    required this.tipoCanal,
    required this.variante,
    required this.impresiones,
    required this.gasto,
    required this.resultados,
    required this.ctr,
    this.costoPorResultado,
  });

  factory AdResult.fromJson(Map<String, dynamic> j) => AdResult(
    tipoCanal: j['tipo_canal'] as String,
    variante: (j['variante'] as num).toInt(),
    impresiones: (j['impresiones'] as num).toInt(),
    gasto: _n(j['gasto']),
    resultados: (j['resultados'] as num).toInt(),
    ctr: (j['ctr'] as num).toDouble(),
    costoPorResultado: j['costo_por_resultado'] == null ? null : _n(j['costo_por_resultado']),
  );

  final String tipoCanal;
  final int variante;
  final int impresiones;
  final double gasto;
  final int resultados;
  final double ctr;
  final double? costoPorResultado;
}

class Prediction {
  Prediction({
    required this.esperados,
    required this.minimo,
    required this.maximo,
    required this.acumulados,
    this.costoPorResultado,
  });

  factory Prediction.fromJson(Map<String, dynamic> j) {
    final rango = (j['rango'] as List?) ?? const [0, 0];
    return Prediction(
      esperados: (j['resultados_esperados'] as num).toInt(),
      minimo: (rango[0] as num).toInt(),
      maximo: (rango[1] as num).toInt(),
      acumulados: (j['resultados_acumulados'] as num?)?.toInt() ?? 0,
      costoPorResultado: j['costo_por_resultado'] == null ? null : _n(j['costo_por_resultado']),
    );
  }

  final int esperados;
  final int minimo;
  final int maximo;
  final int acumulados;
  final double? costoPorResultado;
}

class PlanResults {
  PlanResults({
    required this.simulado,
    required this.dias,
    required this.anuncios,
    this.totales,
    this.prediccion,
  });

  factory PlanResults.fromJson(Map<String, dynamic> j) => PlanResults(
    simulado: j['simulado'] as bool,
    dias: (j['dias'] as List).map((d) => DailyResult.fromJson(d as Map<String, dynamic>)).toList(),
    anuncios: (j['anuncios'] as List)
        .map((a) => AdResult.fromJson(a as Map<String, dynamic>))
        .toList(),
    totales: j['totales'] == null
        ? null
        : DailyResult.fromJson(j['totales'] as Map<String, dynamic>),
    prediccion: j['prediccion'] == null
        ? null
        : Prediction.fromJson(j['prediccion'] as Map<String, dynamic>),
  );

  final bool simulado;
  final List<DailyResult> dias;
  final List<AdResult> anuncios;
  final DailyResult? totales;
  final Prediction? prediccion;

  bool get vacio => dias.isEmpty;
}

class AgentDecision {
  AgentDecision({
    required this.id,
    required this.tipo,
    required this.motivo,
    required this.aplicada,
    required this.simulada,
    required this.dia,
    this.detalle = const {},
  });

  factory AgentDecision.fromJson(Map<String, dynamic> j) => AgentDecision(
    id: j['id'] as String,
    tipo: j['tipo'] as String,
    motivo: j['motivo'] as String,
    aplicada: j['aplicada'] as bool,
    simulada: j['simulada'] as bool,
    dia: DateTime.parse(j['dia'] as String),
    detalle: (j['detalle'] as Map<String, dynamic>?) ?? const {},
  );

  final String id;
  final String tipo;
  final String motivo;
  final bool aplicada;
  final bool simulada;
  final DateTime dia;
  final Map<String, dynamic> detalle;
}

const decisionTitulos = {
  'REDISTRIBUIR': 'Movió presupuesto',
  'MANTENER': 'Mantuvo la distribución',
  'PAUSAR_VARIANTE': 'Pausó un anuncio',
  'PREDICCION': 'Predicción',
  'APRENDIZAJE': 'Lo que aprendió',
};

/// Landing de AdaptAds (una por intención: negocio + oferta + objetivo).
class LandingInfo {
  LandingInfo({
    required this.slug,
    required this.objetivo,
    required this.version,
    required this.estado,
    required this.formulario,
    this.url,
  });

  factory LandingInfo.fromJson(Map<String, dynamic> j) => LandingInfo(
    slug: j['slug'] as String,
    url: j['url'] as String?,
    objetivo: j['objetivo'] as String,
    version: (j['version'] as num).toInt(),
    estado: j['estado'] as String,
    formulario: j['formulario'] as bool? ?? false,
  );

  final String slug;
  final String? url;
  final String objetivo;
  final int version;
  final String estado;
  final bool formulario;
}

class LeadInfo {
  LeadInfo({
    required this.nombre,
    required this.telefono,
    required this.creado,
    this.mensaje,
    this.anuncio,
  });

  factory LeadInfo.fromJson(Map<String, dynamic> j) => LeadInfo(
    nombre: j['nombre'] as String,
    telefono: j['telefono'] as String,
    mensaje: j['mensaje'] as String?,
    anuncio: j['anuncio'] as String?,
    creado: DateTime.parse(j['creado'] as String).toLocal(),
  );

  final String nombre;
  final String telefono;
  final String? mensaje;
  final String? anuncio; // FACEBOOK-v1 …
  final DateTime creado;
}
