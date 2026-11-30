// Modelos que reflejan el contrato de la API (docs/03-contrato-apis.md).

double _d(Object? v) => (v as num).toDouble();
DateTime _date(Object? v) => DateTime.parse(v as String);

const objetivos = {
  'TRAFICO': 'Tráfico',
  'LEADS': 'Leads',
  'CONVERSIONES': 'Conversiones',
  'ALCANCE': 'Alcance',
};

const canales = {
  'FACEBOOK': 'Facebook',
  'INSTAGRAM': 'Instagram',
  'WHATSAPP': 'WhatsApp (canal antiguo)',
};

/// Canales que se pueden agregar. WhatsApp ya no es canal: es el destino del botón de los
/// anuncios (se configura en "Anuncios → Destino").
const canalesNuevos = ['FACEBOOK', 'INSTAGRAM'];

const estadosPlan = {
  'BORRADOR': 'Borrador',
  'OPTIMIZADO': 'Optimizado',
  'LISTO': 'Listo',
  'LANZADO': 'Lanzado',
  'ACTIVO': 'Activo',
  'PAUSADO': 'Pausado',
  'FINALIZADO': 'Finalizado',
};

class Organization {
  Organization({
    required this.id,
    required this.nombre,
    required this.industria,
    required this.moneda,
    required this.rol,
    this.zonaHoraria = 'America/Lima',
    this.whatsapp,
  });

  factory Organization.fromJson(Map<String, dynamic> j) => Organization(
    id: j['id'] as String,
    nombre: j['nombre'] as String,
    industria: j['industria'] as String?,
    moneda: j['moneda'] as String,
    rol: j['rol'] as String,
    zonaHoraria: (j['zona_horaria'] as String?) ?? 'America/Lima',
    whatsapp: j['whatsapp'] as String?,
  );

  final String id;
  final String nombre;
  final String? industria;
  final String moneda;
  final String rol;
  final String zonaHoraria;
  final String? whatsapp;

  bool get puedeEditar => rol == 'OWNER' || rol == 'EDITOR';
}

class Me {
  Me({required this.id, required this.email, required this.organizaciones});

  factory Me.fromJson(Map<String, dynamic> j) => Me(
    id: j['id'] as String,
    email: j['email'] as String?,
    organizaciones: (j['organizaciones'] as List)
        .map((o) => Organization.fromJson(o as Map<String, dynamic>))
        .toList(),
  );

  final String id;
  final String? email;
  final List<Organization> organizaciones;
}

class Industry {
  Industry(this.code, this.nombre);

  factory Industry.fromJson(Map<String, dynamic> j) =>
      Industry(j['code'] as String, j['nombre'] as String);

  final String code;
  final String nombre;
}

class Channel {
  Channel({
    required this.id,
    required this.tipoCanal,
    required this.objetivo,
    required this.budgetType,
    required this.presupuestoAsignado,
    required this.alcanceEstimado,
  });

  factory Channel.fromJson(Map<String, dynamic> j) => Channel(
    id: j['id'] as String,
    tipoCanal: j['tipo_canal'] as String,
    objetivo: j['objetivo'] as String,
    budgetType: j['budget_type'] as String,
    presupuestoAsignado: _d(j['presupuesto_asignado']),
    alcanceEstimado: j['alcance_estimado'] as int?,
  );

  final String id;
  final String tipoCanal;
  final String objetivo;
  final String budgetType;
  final double presupuestoAsignado;
  final int? alcanceEstimado;
}

class Allocation {
  Allocation({
    required this.tipoCanal,
    required this.antes,
    required this.despues,
    required this.porcentaje,
    required this.alcanceEstimado,
  });

  factory Allocation.fromJson(Map<String, dynamic> j) => Allocation(
    tipoCanal: j['tipo_canal'] as String,
    antes: _d(j['antes']),
    despues: _d(j['despues']),
    porcentaje: _d(j['porcentaje']),
    alcanceEstimado: j['alcance_estimado'] as int?,
  );

  final String tipoCanal;
  final double antes;
  final double despues;
  final double porcentaje;
  final int? alcanceEstimado;
}

class Optimization {
  Optimization({
    required this.modo,
    required this.algoritmo,
    required this.explicacion,
    required this.asignaciones,
  });

  factory Optimization.fromJson(Map<String, dynamic> j) => Optimization(
    modo: j['modo'] as String,
    algoritmo: j['algoritmo'] as String,
    explicacion: j['explicacion'] as String,
    asignaciones: (j['asignaciones'] as List)
        .map((a) => Allocation.fromJson(a as Map<String, dynamic>))
        .toList(),
  );

  final String modo;
  final String algoritmo;
  final String explicacion;
  final List<Allocation> asignaciones;
}

class Plan {
  Plan({
    required this.id,
    required this.nombre,
    required this.objetivo,
    required this.presupuestoTotal,
    required this.presupuestoAsignado,
    required this.presupuestoDisponible,
    required this.moneda,
    required this.fechaInicio,
    required this.fechaFin,
    required this.estado,
    required this.totalCanales,
    this.descripcion,
    this.canales = const [],
    this.ultimaOptimizacion,
    this.esDemo = false,
  });

  factory Plan.fromJson(Map<String, dynamic> j) => Plan(
    id: j['id'] as String,
    nombre: j['nombre'] as String,
    objetivo: j['objetivo'] as String,
    presupuestoTotal: _d(j['presupuesto_total']),
    presupuestoAsignado: _d(j['presupuesto_asignado']),
    presupuestoDisponible: _d(j['presupuesto_disponible']),
    moneda: j['moneda'] as String,
    fechaInicio: _date(j['fecha_inicio']),
    fechaFin: _date(j['fecha_fin']),
    estado: j['estado'] as String,
    totalCanales: j['total_canales'] as int,
    descripcion: j['descripcion_negocio'] as String?,
    canales: ((j['canales'] as List?) ?? const [])
        .map((c) => Channel.fromJson(c as Map<String, dynamic>))
        .toList(),
    ultimaOptimizacion: j['ultima_optimizacion'] == null
        ? null
        : Optimization.fromJson(j['ultima_optimizacion'] as Map<String, dynamic>),
    esDemo: (j['es_demo'] as bool?) ?? false,
  );

  final String id;
  final String nombre;
  final String objetivo;
  final double presupuestoTotal;
  final double presupuestoAsignado;
  final double presupuestoDisponible;
  final String moneda;
  final DateTime fechaInicio;
  final DateTime fechaFin;
  final String estado;
  final int totalCanales;
  final String? descripcion;
  final List<Channel> canales;
  final Optimization? ultimaOptimizacion;

  /// Campaña de demostración: métricas simuladas, nunca se publica en Meta.
  final bool esDemo;

  bool get editable => estado == 'BORRADOR' || estado == 'OPTIMIZADO';
  bool get lanzable => !esDemo && (estado == 'OPTIMIZADO' || estado == 'LISTO');

  /// Tiene métricas que mostrar (campaña en Meta o demo).
  bool get conResultados =>
      esDemo || estado == 'ACTIVO' || estado == 'PAUSADO' || estado == 'FINALIZADO';
}

class MetaCampaign {
  MetaCampaign({required this.tipoCanal, required this.estado, this.error});

  factory MetaCampaign.fromJson(Map<String, dynamic> j) => MetaCampaign(
    tipoCanal: j['tipo_canal'] as String,
    estado: j['estado'] as String,
    error: j['error'] as String?,
  );

  final String tipoCanal;
  final String estado;
  final String? error;
}

class MetaStatus {
  MetaStatus({
    required this.planEstado,
    required this.campanas,
    this.lanzamientoEstado,
    this.lanzamientoError,
    this.cambioEstado,
    this.cambioError,
  });

  factory MetaStatus.fromJson(Map<String, dynamic> j) {
    final l = j['lanzamiento'] as Map<String, dynamic>?;
    final c = j['cambio_estado'] as Map<String, dynamic>?;
    return MetaStatus(
      planEstado: j['plan_estado'] as String,
      lanzamientoEstado: l?['estado'] as String?,
      lanzamientoError: l?['error'] as String?,
      cambioEstado: c?['estado'] as String?,
      cambioError: c?['error'] as String?,
      campanas: (j['campanas'] as List)
          .map((c) => MetaCampaign.fromJson(c as Map<String, dynamic>))
          .toList(),
    );
  }

  final String planEstado;
  final String? lanzamientoEstado;
  final String? lanzamientoError;
  final List<MetaCampaign> campanas;

  /// Último activar/pausar (null si nunca se pidió).
  final String? cambioEstado;
  final String? cambioError;

  static bool _vuelo(String? e) => e == 'PENDING' || e == 'DISPATCHED';

  bool get enCurso => _vuelo(lanzamientoEstado) || _vuelo(cambioEstado);
}

/// Lo que se confirma antes de activar: gasto máximo por canal y total.
class ActivationSummary {
  ActivationSummary({
    required this.moneda,
    required this.dias,
    required this.gastoMaximo,
    required this.canales,
  });

  factory ActivationSummary.fromJson(Map<String, dynamic> j) => ActivationSummary(
    moneda: j['moneda'] as String,
    dias: (j['dias'] as num).toInt(),
    gastoMaximo: double.parse(j['gasto_maximo'].toString()),
    canales: {
      for (final c in (j['canales'] as List).cast<Map<String, dynamic>>())
        c['tipo_canal'] as String: double.parse(c['gasto_maximo'].toString()),
    },
  );

  final String moneda;
  final int dias;
  final double gastoMaximo;
  final Map<String, double> canales;
}
