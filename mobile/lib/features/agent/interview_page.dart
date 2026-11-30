import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/models.dart';
import '../../core/models_agent.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Entrevista con el agente: el usuario cuenta qué quiere (aunque sea vago), el agente
/// pregunta solo lo que falta y entrega un diagnóstico con el objetivo y el embudo.
class InterviewPage extends ConsumerStatefulWidget {
  const InterviewPage({this.planId, super.key});

  final String? planId;

  @override
  ConsumerState<InterviewPage> createState() => _InterviewPageState();
}

class _InterviewPageState extends ConsumerState<InterviewPage> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  AgentSessionState? _s;
  bool _busy = false;
  bool _creando = false; // el agente está armando el plan (tarda unos segundos)

  static const _ejemplos = [
    'Quiero hacerme más conocido en mi zona',
    'Quiero más pedidos por WhatsApp',
    'Quiero vender más este mes',
  ];

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _run(Future<AgentSessionState> Function() call) async {
    setState(() => _busy = true);
    try {
      final s = await call();
      setState(() => _s = s);
      _input.clear();
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scroll.hasClients) {
          _scroll.animateTo(
            _scroll.position.maxScrollExtent,
            duration: const Duration(milliseconds: 300),
            curve: Curves.easeOut,
          );
        }
      });
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _start(String mensaje) {
    if (mensaje.trim().length < 3) return;
    _run(() => ref.read(apiProvider).startInterview(mensaje.trim(), planId: widget.planId));
  }

  void _answer({Object? valor, String? texto}) {
    final s = _s!;
    _run(
      () => ref
          .read(apiProvider)
          .answerInterview(s.id, preguntaId: s.pregunta!.id, valor: valor, texto: texto),
    );
  }

  Future<void> _usarDiagnostico(Diagnosis d) async {
    final api = ref.read(apiProvider);
    if (widget.planId == null) {
      await _crearPlanCompleto();
      return;
    }
    try {
      final p = await api.plan(widget.planId!);
      if (!p.editable) {
        if (mounted) showError(context, 'El plan ya no es editable (estado ${p.estado}).');
        return;
      }
      await api.updatePlan(p.id, {
        'nombre': p.nombre,
        'objetivo': d.objetivoPlan,
        'presupuesto_total': p.presupuestoTotal,
        'moneda': p.moneda,
        'fecha_inicio': apiDate(p.fechaInicio),
        'fecha_fin': apiDate(p.fechaFin),
        'descripcion_negocio': ?p.descripcion,
      });
      ref.invalidate(planProvider(p.id));
      ref.invalidate(plansProvider);
      if (mounted) {
        showInfo(context, 'Plan actualizado: objetivo ${objetivos[d.objetivoPlan]}.');
        context.pop();
      }
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  /// El agente arma TODO el plan (fechas, presupuesto, canales, público, textos y
  /// optimización) y se abre su detalle para revisarlo.
  Future<void> _crearPlanCompleto() async {
    final s = _s;
    if (s == null) return;
    setState(() {
      _busy = true;
      _creando = true;
    });
    try {
      final r = await ref.read(apiProvider).createPlanFromSession(s.id);
      ref.invalidate(plansProvider);
      if (!mounted) return;
      final notas = [...r.supuestos, ...r.pendientes];
      if (notas.isNotEmpty) {
        await showDialog<void>(
          context: context,
          builder: (c) => AlertDialog(
            title: const Text('El agente configuró tu campaña'),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Revísala antes de lanzar. Esto es lo que decidió por ti:'),
                  const SizedBox(height: 8),
                  for (final n in notas)
                    Padding(padding: const EdgeInsets.only(bottom: 6), child: Text('• $n')),
                ],
              ),
            ),
            actions: [
              FilledButton(onPressed: () => Navigator.pop(c), child: const Text('Ver mi plan')),
            ],
          ),
        );
      } else {
        showInfo(context, 'El agente configuró tu campaña; revísala antes de lanzar.');
      }
      if (mounted) context.pushReplacement('/planes/${r.plan.id}');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _creando = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = _s;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Asistente de marketing'),
        bottom: s == null
            ? null
            : PreferredSize(
                preferredSize: const Size.fromHeight(4),
                child: LinearProgressIndicator(value: s.completitud.clamp(0, 1).toDouble()),
              ),
      ),
      body: SafeArea(
        child: Column(
          children: [
            Expanded(child: s == null ? _intro() : _chat(s)),
            if (_busy) const LinearProgressIndicator(minHeight: 2),
            if (_creando)
              const Padding(
                padding: EdgeInsets.fromLTRB(16, 12, 16, 0),
                child: Text(
                  'El agente está configurando tu campaña: público, canales, textos y '
                  'presupuesto. Esto toma unos segundos…',
                  textAlign: TextAlign.center,
                ),
              ),
            if (s == null) _composer(onSend: _start, hint: 'Cuéntame qué quieres lograr…'),
            if (s != null && s.pregunta != null && !s.diagnosticado) _questionInput(s),
          ],
        ),
      ),
    );
  }

  Widget _intro() {
    final t = Theme.of(context).textTheme;
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Icon(Icons.psychology_alt_outlined, size: 56, color: Theme.of(context).colorScheme.primary),
        const SizedBox(height: 12),
        Text(
          '¿Qué quieres lograr con tu negocio?',
          style: t.titleLarge,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 8),
        Text(
          'Escríbelo con tus palabras. Te haré unas pocas preguntas para entender tu negocio y '
          'te recomendaré la mejor estrategia.',
          textAlign: TextAlign.center,
          style: t.bodyMedium,
        ),
        const SizedBox(height: 20),
        for (final e in _ejemplos)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: OutlinedButton(onPressed: _busy ? null : () => _start(e), child: Text(e)),
          ),
      ],
    );
  }

  Widget _chat(AgentSessionState s) => ListView(
    controller: _scroll,
    padding: const EdgeInsets.all(12),
    children: [
      for (final m in s.mensajes)
        if (m.tipo != 'diagnostico') _Bubble(m),
      if (s.diagnosticado && s.diagnostico != null)
        _DiagnosisCard(
          d: s.diagnostico!,
          tienePlan: widget.planId != null,
          onUse: () => _usarDiagnostico(s.diagnostico!),
        ),
    ],
  );

  Widget _questionInput(AgentSessionState s) {
    final q = s.pregunta!;
    final opciones = q.tipo == 'si_no' ? const ['sí', 'no'] : q.opciones;
    return Material(
      elevation: 4,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (opciones.isNotEmpty)
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  for (final o in opciones)
                    ActionChip(
                      label: Text(
                        etiquetasOpcion[o] ?? (o == 'sí' ? 'Sí' : (o == 'no' ? 'No' : o)),
                      ),
                      onPressed: _busy ? null : () => _answer(valor: o),
                    ),
                ],
              ),
            if (q.tipo == 'texto' || q.tipo == 'numero')
              _composer(
                onSend: (v) => q.tipo == 'numero' ? _answer(valor: v) : _answer(texto: v),
                hint: q.tipo == 'numero' ? 'Escribe un número' : 'Escribe tu respuesta…',
                numeric: q.tipo == 'numero',
                padding: EdgeInsets.zero,
              ),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  'Pregunta ${s.preguntasHechas + 1} · perfil ${(s.completitud * 100).round()}%',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                TextButton(
                  onPressed: _busy
                      ? null
                      : () => _run(() => ref.read(apiProvider).finishInterview(s.id)),
                  child: const Text('Saltar y diagnosticar'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _composer({
    required void Function(String) onSend,
    required String hint,
    bool numeric = false,
    EdgeInsets padding = const EdgeInsets.fromLTRB(12, 8, 12, 12),
  }) => Padding(
    padding: padding,
    child: Row(
      children: [
        Expanded(
          child: TextField(
            controller: _input,
            enabled: !_busy,
            minLines: 1,
            maxLines: 4,
            keyboardType: numeric ? TextInputType.number : TextInputType.multiline,
            inputFormatters: numeric
                ? [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))]
                : null,
            decoration: InputDecoration(hintText: hint, border: const OutlineInputBorder()),
          ),
        ),
        const SizedBox(width: 8),
        IconButton.filled(
          onPressed: _busy ? null : () => onSend(_input.text),
          icon: const Icon(Icons.send),
        ),
      ],
    ),
  );
}

class _Bubble extends StatelessWidget {
  const _Bubble(this.m);

  final AgentMessage m;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final agente = m.esAgente;
    return Align(
      alignment: agente ? Alignment.centerLeft : Alignment.centerRight,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 4),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.8),
        decoration: BoxDecoration(
          color: agente ? scheme.surfaceContainerHighest : scheme.primaryContainer,
          borderRadius: BorderRadius.circular(16),
        ),
        child: Text(m.texto),
      ),
    );
  }
}

class _DiagnosisCard extends StatelessWidget {
  const _DiagnosisCard({required this.d, required this.tienePlan, required this.onUse});

  final Diagnosis d;
  final bool tienePlan;
  final VoidCallback onUse;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    return Card(
      margin: const EdgeInsets.only(top: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.insights),
                const SizedBox(width: 8),
                Expanded(child: Text('Diagnóstico', style: t.titleLarge)),
                Chip(
                  label: Text(d.origen == 'IA' ? 'IA' : 'Reglas'),
                  visualDensity: VisualDensity.compact,
                  side: BorderSide.none,
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(d.resumen, style: t.bodyMedium),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                Chip(
                  avatar: const Icon(Icons.flag_outlined, size: 18),
                  label: Text(etapas[d.etapa] ?? d.etapa),
                ),
                Chip(
                  avatar: const Icon(Icons.track_changes, size: 18),
                  label: Text(objetivosMarketing[d.objetivoMarketing] ?? d.objetivoMarketing),
                ),
                Chip(
                  avatar: const Icon(Icons.payments_outlined, size: 18),
                  label: Text('Mín. ${money(d.presupuestoMinimoDiario, 'PEN')}/día'),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Text('Embudo recomendado', style: t.titleSmall),
            for (final f in d.embudo) ...[
              const SizedBox(height: 8),
              Text(
                '${fasesEmbudo[f.fase] ?? f.fase} · ${objetivosMarketing[f.objetivo] ?? f.objetivo} · '
                '${f.porcentaje.toStringAsFixed(0)}%',
              ),
              LinearProgressIndicator(
                value: f.porcentaje / 100,
                minHeight: 8,
                borderRadius: BorderRadius.circular(4),
              ),
              Text(f.porQue, style: t.bodySmall),
            ],
            const SizedBox(height: 12),
            Text('Canales: ${d.canales.map((c) => canales[c] ?? c).join(', ')}'),
            if (d.riesgos.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text('Riesgos', style: t.titleSmall?.copyWith(color: scheme.error)),
              for (final r in d.riesgos) Text('• $r'),
            ],
            if (d.pasos.isNotEmpty) ...[
              const SizedBox(height: 12),
              Text('Siguientes pasos', style: t.titleSmall),
              for (final p in d.pasos) Text('• $p'),
            ],
            const SizedBox(height: 16),
            FilledButton.icon(
              onPressed: onUse,
              icon: const Icon(Icons.arrow_forward),
              label: Text(
                tienePlan ? 'Aplicar objetivo al plan' : 'Crear mi campaña con este diagnóstico',
              ),
            ),
          ],
        ),
      ),
    );
  }
}
