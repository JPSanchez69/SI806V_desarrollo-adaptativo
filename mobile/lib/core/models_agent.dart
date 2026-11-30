import 'models.dart';

// Modelos del agente: entrevista adaptativa y diagnóstico.

double _d(Object? v) => ((v as num?) ?? 0).toDouble();

const etapas = {
  'NUEVO': 'Negocio nuevo',
  'CRECIMIENTO': 'En crecimiento',
  'CONSOLIDADO': 'Consolidado',
};

const objetivosMarketing = {
  'RECONOCIMIENTO': 'Que te conozcan',
  'TRAFICO': 'Visitas',
  'MENSAJES': 'Mensajes y pedidos',
  'LEADS': 'Contactos interesados',
  'VENTAS': 'Ventas',
};

const fasesEmbudo = {
  'DESCUBRIMIENTO': 'Descubrimiento',
  'CONSIDERACION': 'Consideración',
  'CONVERSION': 'Conversión',
};

/// Etiquetas legibles para las opciones que envía el backend.
const etiquetasOpcion = {
  'LOCAL': 'En mi local',
  'DELIVERY': 'Solo delivery',
  'AMBOS': 'Local y delivery',
  'ONLINE': 'Solo online',
};

class AgentQuestion {
  AgentQuestion({
    required this.id,
    required this.texto,
    required this.tipo,
    required this.opciones,
  });

  factory AgentQuestion.fromJson(Map<String, dynamic> j) => AgentQuestion(
    id: j['id'] as String,
    texto: j['texto'] as String,
    tipo: j['tipo'] as String,
    opciones: ((j['opciones'] as List?) ?? const []).cast<String>(),
  );

  final String id;
  final String texto;
  final String tipo; // opcion | texto | numero | si_no
  final List<String> opciones;
}

class AgentMessage {
  AgentMessage({required this.rol, required this.texto, this.tipo});

  factory AgentMessage.fromJson(Map<String, dynamic> j) => AgentMessage(
    rol: j['rol'] as String,
    texto: j['texto'] as String,
    tipo: j['tipo'] as String?,
  );

  final String rol; // agente | usuario
  final String texto;
  final String? tipo; // pregunta | info | diagnostico
  bool get esAgente => rol == 'agente';
}

class FunnelStage {
  FunnelStage(this.fase, this.objetivo, this.porcentaje, this.porQue);

  factory FunnelStage.fromJson(Map<String, dynamic> j) => FunnelStage(
    j['fase'] as String,
    j['objetivo'] as String,
    _d(j['porcentaje']),
    j['por_que'] as String,
  );

  final String fase;
  final String objetivo;
  final double porcentaje;
  final String porQue;
}

class Diagnosis {
  Diagnosis({
    required this.etapa,
    required this.objetivoMarketing,
    required this.objetivoPlan,
    required this.resumen,
    required this.embudo,
    required this.canales,
    required this.presupuestoMinimoDiario,
    required this.riesgos,
    required this.pasos,
    required this.origen,
  });

  factory Diagnosis.fromJson(Map<String, dynamic> j) => Diagnosis(
    etapa: j['etapa'] as String,
    objetivoMarketing: j['objetivo_marketing'] as String,
    objetivoPlan: j['objetivo_plan'] as String,
    resumen: j['resumen'] as String,
    embudo: (j['embudo'] as List)
        .map((e) => FunnelStage.fromJson(e as Map<String, dynamic>))
        .toList(),
    canales: (j['canales_sugeridos'] as List).cast<String>(),
    presupuestoMinimoDiario: _d(j['presupuesto_minimo_diario_pen']),
    riesgos: ((j['riesgos'] as List?) ?? const []).cast<String>(),
    pasos: ((j['siguientes_pasos'] as List?) ?? const []).cast<String>(),
    origen: (j['origen'] as String?) ?? 'REGLAS',
  );

  final String etapa;
  final String objetivoMarketing;
  final String objetivoPlan;
  final String resumen;
  final List<FunnelStage> embudo;
  final List<String> canales;
  final double presupuestoMinimoDiario;
  final List<String> riesgos;
  final List<String> pasos;
  final String origen;
}

class AgentSessionState {
  AgentSessionState({
    required this.id,
    required this.estado,
    required this.mensajes,
    required this.completitud,
    required this.preguntasHechas,
    this.planId,
    this.pregunta,
    this.diagnostico,
  });

  factory AgentSessionState.fromJson(Map<String, dynamic> j) => AgentSessionState(
    id: j['id'] as String,
    estado: j['estado'] as String,
    planId: j['plan_id'] as String?,
    mensajes: (j['mensajes'] as List)
        .map((m) => AgentMessage.fromJson(m as Map<String, dynamic>))
        .toList(),
    pregunta: j['pregunta'] == null
        ? null
        : AgentQuestion.fromJson(j['pregunta'] as Map<String, dynamic>),
    diagnostico: j['diagnostico'] == null
        ? null
        : Diagnosis.fromJson(j['diagnostico'] as Map<String, dynamic>),
    completitud: _d(j['completitud']),
    preguntasHechas: (j['preguntas_hechas'] as num?)?.toInt() ?? 0,
  );

  final String id;
  final String estado; // DESCUBRIR | DIAGNOSTICADO | CERRADA
  final String? planId;
  final List<AgentMessage> mensajes;
  final AgentQuestion? pregunta;
  final Diagnosis? diagnostico;
  final double completitud;
  final int preguntasHechas;

  bool get diagnosticado => estado == 'DIAGNOSTICADO';
}

/// Resultado de "crear plan con el asistente": el plan listo y lo que el agente supuso.
class PlanFromSession {
  PlanFromSession({
    required this.plan,
    required this.supuestos,
    required this.pendientes,
    required this.nuevo,
  });

  factory PlanFromSession.fromJson(Map<String, dynamic> j) => PlanFromSession(
    plan: Plan.fromJson(j['plan'] as Map<String, dynamic>),
    supuestos: ((j['supuestos'] as List?) ?? const []).cast<String>(),
    pendientes: ((j['pendientes'] as List?) ?? const []).cast<String>(),
    nuevo: j['nuevo'] as bool? ?? true,
  );

  final Plan plan;
  final List<String> supuestos;
  final List<String> pendientes;
  final bool nuevo;
}
