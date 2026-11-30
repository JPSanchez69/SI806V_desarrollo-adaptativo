import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';
import '../ai/ai_card.dart';
import '../creatives/ads_card.dart';
import '../results/leads_card.dart';
import '../results/results_card.dart';

const _canalIcon = {
  'FACEBOOK': Icons.facebook,
  'INSTAGRAM': Icons.camera_alt_outlined,
  'WHATSAPP': Icons.chat_outlined,
};

class PlanDetailPage extends ConsumerWidget {
  const PlanDetailPage({required this.planId, super.key});

  final String planId;

  void _refresh(WidgetRef ref) {
    ref.invalidate(planProvider(planId));
    ref.invalidate(plansProvider);
  }

  Future<void> _run(
    BuildContext context,
    WidgetRef ref,
    Future<void> Function() action, {
    String? ok,
  }) async {
    try {
      await action();
      _refresh(ref);
      if (ok != null && context.mounted) showInfo(context, ok);
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final plan = ref.watch(planProvider(planId));
    return plan.when(
      loading: () => Scaffold(appBar: AppBar(), body: const WakingIndicator()),
      error: (e, _) => Scaffold(
        appBar: AppBar(),
        body: ErrorRetry(error: e, onRetry: () => ref.invalidate(planProvider(planId))),
      ),
      data: (p) => Scaffold(
        appBar: AppBar(
          title: Text(p.nombre),
          actions: [
            PopupMenuButton<String>(
              onSelected: (v) async {
                if (v == 'editar') context.push('/planes/${p.id}/editar');
                if (v == 'eliminar' &&
                    await _confirm(context, '¿Eliminar el plan "${p.nombre}"?')) {
                  try {
                    await ref.read(apiProvider).deletePlan(p.id);
                    ref.invalidate(plansProvider);
                    if (context.mounted) context.pop();
                  } catch (e) {
                    if (context.mounted) showError(context, e);
                  }
                }
              },
              itemBuilder: (_) => [
                if (p.editable) const PopupMenuItem(value: 'editar', child: Text('Editar')),
                const PopupMenuItem(value: 'eliminar', child: Text('Eliminar')),
              ],
            ),
          ],
        ),
        body: RefreshIndicator(
          onRefresh: () {
            ref.invalidate(resultsProvider(planId));
            ref.invalidate(decisionsProvider(planId));
            ref.invalidate(leadsProvider(planId));
            return ref.refresh(planProvider(planId).future);
          },
          child: ListView(
            padding: const EdgeInsets.all(12),
            children: [
              if (p.esDemo) ...[const SimulationBanner(), const SizedBox(height: 12)],
              _Summary(plan: p),
              const SizedBox(height: 12),
              _Channels(
                plan: p,
                run: (a, {ok}) => _run(context, ref, a, ok: ok),
              ),
              const SizedBox(height: 12),
              if (p.conResultados) ...[
                ResultsCard(plan: p),
                const SizedBox(height: 12),
                DecisionsCard(plan: p),
                const SizedBox(height: 12),
              ],
              if (!p.esDemo) ...[LeadsCard(plan: p), const SizedBox(height: 12)],
              if (!p.esDemo) ...[
                AiProposalCard(plan: p, onApplied: () => _refresh(ref)),
                const SizedBox(height: 12),
                _OptimizationCard(
                  plan: p,
                  run: (a, {ok}) => _run(context, ref, a, ok: ok),
                ),
                const SizedBox(height: 12),
                AdsCard(plan: p),
                const SizedBox(height: 12),
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.account_tree_outlined),
                    title: const Text('Estructura de la campaña'),
                    subtitle: const Text(
                      'Campaña, conjunto de anuncios (público, ubicaciones, presupuesto) y '
                      'anuncios',
                    ),
                    trailing: const Icon(Icons.chevron_right),
                    onTap: () => context.push('/planes/${p.id}/estructura'),
                  ),
                ),
                const SizedBox(height: 12),
                _MetaCard(plan: p, onChanged: () => _refresh(ref)),
              ],
              const SizedBox(height: 24),
            ],
          ),
        ),
      ),
    );
  }
}

typedef _Runner = Future<void> Function(Future<void> Function() action, {String? ok});

Future<bool> _confirm(BuildContext context, String msg, {String ok = 'Sí'}) async =>
    await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        content: Text(msg),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancelar')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(ok)),
        ],
      ),
    ) ??
    false;

class _Summary extends StatelessWidget {
  const _Summary({required this.plan});

  final Plan plan;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final ratio = plan.presupuestoTotal == 0
        ? 0.0
        : plan.presupuestoAsignado / plan.presupuestoTotal;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(child: Text('Objetivo: ${objetivos[plan.objetivo]}', style: t.titleSmall)),
                EstadoChip(plan.estado),
              ],
            ),
            Text('${fmtDate(plan.fechaInicio)} – ${fmtDate(plan.fechaFin)}', style: t.bodySmall),
            if (plan.descripcion != null) ...[
              const SizedBox(height: 8),
              Text(plan.descripcion!, style: t.bodyMedium),
            ],
            const SizedBox(height: 16),
            Text(money(plan.presupuestoTotal, plan.moneda), style: t.headlineSmall),
            const SizedBox(height: 8),
            LinearProgressIndicator(
              value: ratio.clamp(0, 1).toDouble(),
              minHeight: 8,
              borderRadius: BorderRadius.circular(4),
            ),
            const SizedBox(height: 6),
            Text(
              'Asignado ${money(plan.presupuestoAsignado, plan.moneda)} · '
              'Disponible ${money(plan.presupuestoDisponible, plan.moneda)}',
              style: t.bodySmall,
            ),
          ],
        ),
      ),
    );
  }
}

class _Channels extends ConsumerWidget {
  const _Channels({required this.plan, required this.run});

  final Plan plan;
  final _Runner run;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final api = ref.read(apiProvider);
    final usados = plan.canales.map((c) => c.tipoCanal).toSet();
    final libres = canalesNuevos.where((k) => !usados.contains(k)).toList();
    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            ListTile(
              title: Text('Canales', style: Theme.of(context).textTheme.titleMedium),
              trailing: plan.editable && libres.isNotEmpty
                  ? TextButton.icon(
                      icon: const Icon(Icons.add),
                      label: const Text('Agregar'),
                      onPressed: () async {
                        final body = await _channelSheet(context, plan, libres: libres);
                        if (body != null) {
                          await run(() => api.addChannel(plan.id, body), ok: 'Canal agregado');
                        }
                      },
                    )
                  : null,
            ),
            if (plan.canales.isEmpty)
              const Padding(
                padding: EdgeInsets.fromLTRB(16, 0, 16, 12),
                child: Text(
                  'Agrega Facebook o Instagram para distribuir el presupuesto. Para recibir '
                  'mensajes, elige WhatsApp como destino en Anuncios.',
                ),
              ),
            for (final c in plan.canales)
              ListTile(
                leading: Icon(_canalIcon[c.tipoCanal]),
                title: Text(
                  '${canales[c.tipoCanal]} · ${money(c.presupuestoAsignado, plan.moneda)}',
                ),
                subtitle: Text(
                  '${objetivos[c.objetivo]} · ${c.budgetType == 'DAILY' ? 'diario' : 'total'}'
                  '${c.alcanceEstimado != null ? ' · alcance ≈ ${fmtInt(c.alcanceEstimado)}' : ''}',
                ),
                trailing: plan.editable
                    ? PopupMenuButton<String>(
                        onSelected: (v) async {
                          if (v == 'editar') {
                            final body = await _channelSheet(context, plan, channel: c);
                            if (body != null) {
                              await run(
                                () => api.updateChannel(plan.id, c.id, body),
                                ok: 'Canal actualizado',
                              );
                            }
                          } else if (await _confirm(context, '¿Quitar ${canales[c.tipoCanal]}?')) {
                            await run(() => api.deleteChannel(plan.id, c.id));
                          }
                        },
                        itemBuilder: (_) => const [
                          PopupMenuItem(value: 'editar', child: Text('Editar monto')),
                          PopupMenuItem(value: 'quitar', child: Text('Quitar')),
                        ],
                      )
                    : null,
              ),
          ],
        ),
      ),
    );
  }
}

/// Hoja inferior para agregar (libres != null) o editar (channel != null) un canal.
Future<Map<String, dynamic>?> _channelSheet(
  BuildContext context,
  Plan plan, {
  List<String>? libres,
  Channel? channel,
}) {
  final form = GlobalKey<FormState>();
  final monto = TextEditingController(
    text:
        channel?.presupuestoAsignado.toStringAsFixed(2) ??
        plan.presupuestoDisponible.toStringAsFixed(2),
  );
  var tipo = channel?.tipoCanal ?? libres!.first;
  var objetivo = channel?.objetivo ?? plan.objetivo;

  return showModalBottomSheet<Map<String, dynamic>>(
    context: context,
    isScrollControlled: true,
    builder: (c) => StatefulBuilder(
      builder: (c, setState) => Padding(
        padding: EdgeInsets.fromLTRB(20, 20, 20, MediaQuery.of(c).viewInsets.bottom + 20),
        child: Form(
          key: form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                channel == null ? 'Agregar canal' : 'Editar ${canales[tipo]}',
                style: Theme.of(c).textTheme.titleLarge,
              ),
              const SizedBox(height: 16),
              if (channel == null) ...[
                SegmentedButton<String>(
                  segments: [
                    for (final k in libres!) ButtonSegment(value: k, label: Text(canales[k]!)),
                  ],
                  selected: {tipo},
                  onSelectionChanged: (s) => setState(() => tipo = s.first),
                ),
                const SizedBox(height: 12),
              ],
              DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: objetivo,
                decoration: const InputDecoration(
                  labelText: 'Objetivo del canal',
                  border: OutlineInputBorder(),
                ),
                items: [
                  for (final e in objetivos.entries)
                    DropdownMenuItem(
                      value: e.key,
                      child: Text(e.value, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: (v) => objetivo = v ?? objetivo,
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: monto,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
                decoration: InputDecoration(
                  labelText: 'Monto (${plan.moneda})',
                  helperText:
                      'Disponible: ${money(plan.presupuestoDisponible + (channel?.presupuestoAsignado ?? 0), plan.moneda)}',
                  border: const OutlineInputBorder(),
                ),
                validator: (v) {
                  final n = double.tryParse((v ?? '').replaceAll(',', '.'));
                  if (n == null || n < 0) return 'Monto inválido';
                  return null;
                },
              ),
              const SizedBox(height: 20),
              FilledButton(
                onPressed: () {
                  if (!form.currentState!.validate()) return;
                  final amount = double.parse(monto.text.replaceAll(',', '.'));
                  Navigator.pop(c, {
                    if (channel == null) 'tipo_canal': tipo,
                    'objetivo': objetivo,
                    'presupuesto_asignado': amount,
                  });
                },
                child: const Text('Guardar'),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}

class _OptimizationCard extends ConsumerWidget {
  const _OptimizationCard({required this.plan, required this.run});

  final Plan plan;
  final _Runner run;

  Future<void> _optimize(BuildContext context, WidgetRef ref, {required bool aplicar}) async {
    try {
      final result = await ref.read(apiProvider).optimize(plan.id, aplicar: aplicar);
      ref.invalidate(planProvider(plan.id));
      ref.invalidate(plansProvider);
      if (context.mounted) {
        await showModalBottomSheet<void>(
          context: context,
          isScrollControlled: true,
          builder: (_) => _OptimizationResult(result: result, moneda: plan.moneda),
        );
      }
    } catch (e) {
      if (context.mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final last = plan.ultimaOptimizacion;
    final t = Theme.of(context).textTheme;
    final puede = plan.editable && plan.canales.isNotEmpty;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.auto_awesome),
                const SizedBox(width: 8),
                Text('Optimización adaptativa', style: t.titleMedium),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              last?.explicacion ?? 'El optimizador reparte el presupuesto entre tus canales según tu rubro y objetivo.',
              style: t.bodyMedium,
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: puede ? () => _optimize(context, ref, aplicar: false) : null,
                    child: const Text('Simular'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: FilledButton(
                    onPressed: puede ? () => _optimize(context, ref, aplicar: true) : null,
                    child: const Text('Optimizar'),
                  ),
                ),
              ],
            ),
            if (!puede && plan.editable)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text('Agrega al menos un canal para optimizar.', style: t.bodySmall),
              ),
          ],
        ),
      ),
    );
  }
}

class _OptimizationResult extends StatelessWidget {
  const _OptimizationResult({required this.result, required this.moneda});

  final Optimization result;
  final String moneda;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              result.modo == 'APLICAR' ? 'Presupuesto optimizado' : 'Simulación',
              style: t.titleLarge,
            ),
            const SizedBox(height: 12),
            for (final a in result.asignaciones)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: Icon(_canalIcon[a.tipoCanal]),
                title: Text(
                  '${canales[a.tipoCanal]}: ${money(a.despues, moneda)} (${a.porcentaje.toStringAsFixed(1)}%)',
                ),
                subtitle: Text(
                  'Antes ${money(a.antes, moneda)} · alcance ≈ ${fmtInt(a.alcanceEstimado)} personas',
                ),
              ),
            const Divider(),
            Text(result.explicacion, style: t.bodyMedium),
            const SizedBox(height: 12),
            if (result.modo != 'APLICAR')
              Text(
                'Es una simulación: tu plan no cambió. Usa "Optimizar" para aplicarla.',
                style: t.bodySmall,
              ),
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerRight,
              child: FilledButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('Entendido'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Lanzamiento a Meta: botón + estado (se refresca solo mientras está en curso).
class _MetaCard extends ConsumerStatefulWidget {
  const _MetaCard({required this.plan, required this.onChanged});

  final Plan plan;
  final VoidCallback onChanged;

  @override
  ConsumerState<_MetaCard> createState() => _MetaCardState();
}

class _MetaCardState extends ConsumerState<_MetaCard> {
  Timer? _poll;
  bool _launching = false;

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  void _ensurePolling(bool enCurso) {
    if (enCurso && _poll == null) {
      _poll = Timer.periodic(const Duration(seconds: 5), (_) {
        ref.invalidate(metaStatusProvider(widget.plan.id));
      });
    } else if (!enCurso && _poll != null) {
      _poll?.cancel();
      _poll = null;
      widget.onChanged();
    }
  }

  Future<void> _launch() async {
    final ok = await _confirm(
      context,
      'Se creará una campaña por canal en tu cuenta de Meta, todas EN PAUSA (no se gasta dinero '
      'hasta que las actives). ¿Continuar?',
      ok: 'Lanzar',
    );
    if (!ok) return;
    setState(() => _launching = true);
    try {
      await ref.read(apiProvider).launch(widget.plan.id);
      ref.invalidate(metaStatusProvider(widget.plan.id));
      if (mounted) showInfo(context, 'Lanzamiento en proceso…');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _launching = false);
    }
  }

  Future<void> _activate() async {
    setState(() => _launching = true);
    try {
      final api = ref.read(apiProvider);
      final s = await api.activationSummary(widget.plan.id);
      if (!mounted) return;
      final detalle = s.canales.entries
          .map((e) => '• ${canales[e.key] ?? e.key}: ${s.moneda} ${e.value.toStringAsFixed(2)}')
          .join('\n');
      final ok = await _confirm(
        context,
        'Las campañas empezarán a mostrarse y Meta cobrará a tu cuenta publicitaria.\n\n'
        'Se gastarán hasta ${s.moneda} ${s.gastoMaximo.toStringAsFixed(2)} '
        'en ${s.dias} día(s):\n$detalle\n\nPuedes pausarlas en cualquier momento.',
        ok: 'Activar y gastar',
      );
      if (!ok) return;
      await api.activate(widget.plan.id, monto: s.gastoMaximo);
      ref.invalidate(metaStatusProvider(widget.plan.id));
      if (mounted) showInfo(context, 'Activación en proceso…');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _launching = false);
    }
  }

  Future<void> _pause() async {
    setState(() => _launching = true);
    try {
      await ref.read(apiProvider).pause(widget.plan.id);
      ref.invalidate(metaStatusProvider(widget.plan.id));
      if (mounted) showInfo(context, 'Pausando campañas…');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _launching = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.plan;
    final t = Theme.of(context).textTheme;
    const enMeta = {'LANZADO', 'ACTIVO', 'PAUSADO'};
    final showStatus = enMeta.contains(p.estado) || p.lanzable;
    final status = showStatus ? ref.watch(metaStatusProvider(p.id)) : null;
    final st = status?.value;
    WidgetsBinding.instance.addPostFrameCallback((_) => _ensurePolling(st?.enCurso ?? false));

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.rocket_launch_outlined),
                const SizedBox(width: 8),
                Text('Campañas en Meta', style: t.titleMedium),
              ],
            ),
            const SizedBox(height: 8),
            if (!showStatus)
              Text('Optimiza el presupuesto para poder lanzar las campañas.', style: t.bodyMedium),
            if (st != null && st.lanzamientoEstado != null) ...[
              Text(
                'Último lanzamiento: ${_estadoLanzamiento(st.lanzamientoEstado!)}',
                style: t.bodyMedium,
              ),
              if (st.enCurso)
                const Padding(padding: EdgeInsets.only(top: 8), child: LinearProgressIndicator()),
              if (st.lanzamientoError != null)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    st.lanzamientoError!,
                    style: t.bodySmall?.copyWith(color: Theme.of(context).colorScheme.error),
                  ),
                ),
            ],
            if (st != null)
              for (final c in st.campanas)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(_canalIcon[c.tipoCanal]),
                  title: Text(canales[c.tipoCanal] ?? c.tipoCanal),
                  subtitle: c.error != null ? Text(c.error!, maxLines: 3) : null,
                  trailing: EstadoChip(c.estado),
                ),
            if (status?.hasError ?? false)
              Text('No se pudo consultar el estado: ${status!.error}', style: t.bodySmall),
            if (p.lanzable && !(st?.enCurso ?? false)) ...[
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed: _launching ? null : _launch,
                icon: const Icon(Icons.send),
                label: Text(_launching ? 'Enviando…' : 'Lanzar a Meta (en pausa)'),
              ),
            ],
            if (st?.cambioError != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  st!.cambioError!,
                  style: t.bodySmall?.copyWith(color: Theme.of(context).colorScheme.error),
                ),
              ),
            if (st != null && !st.enCurso && st.campanas.isNotEmpty) ...[
              if (p.estado == 'LANZADO' || p.estado == 'PAUSADO') ...[
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: _launching ? null : _activate,
                  icon: const Icon(Icons.play_arrow),
                  label: const Text('Activar campañas'),
                ),
              ],
              if (p.estado == 'ACTIVO') ...[
                const SizedBox(height: 12),
                OutlinedButton.icon(
                  onPressed: _launching ? null : _pause,
                  icon: const Icon(Icons.pause),
                  label: const Text('Pausar campañas'),
                ),
              ],
            ],
          ],
        ),
      ),
    );
  }

  String _estadoLanzamiento(String e) => switch (e) {
    'PENDING' || 'DISPATCHED' => 'en proceso',
    'DONE' => 'completado',
    'FAILED' => 'con errores',
    _ => e,
  };
}
