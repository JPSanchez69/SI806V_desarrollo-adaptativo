import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/models.dart';
import '../../core/models_ai.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Tarjeta del asistente: "Proponer con IA", ver la última propuesta y aplicarla.
class AiProposalCard extends ConsumerStatefulWidget {
  const AiProposalCard({required this.plan, required this.onApplied, super.key});

  final Plan plan;
  final VoidCallback onApplied;

  @override
  ConsumerState<AiProposalCard> createState() => _AiProposalCardState();
}

class _AiProposalCardState extends ConsumerState<AiProposalCard> {
  bool _loading = false;

  Future<void> _propose() async {
    setState(() => _loading = true);
    try {
      final p = await ref.read(apiProvider).propose(widget.plan.id);
      ref.invalidate(latestProposalProvider(widget.plan.id));
      if (mounted) await _show(p);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _show(Proposal p) async {
    final apply = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _ProposalSheet(proposal: p, plan: widget.plan),
    );
    if (apply != true || !mounted) return;
    try {
      final api = ref.read(apiProvider);
      await api.applyProposal(widget.plan.id, p.id);
      // Flujo guiado: aplicar → optimizar → listo para lanzar.
      var optimizado = true;
      try {
        await api.optimize(widget.plan.id, aplicar: true);
      } catch (_) {
        optimizado = false; // p. ej. presupuesto insuficiente: el usuario lo verá en Optimizar
      }
      ref.invalidate(latestProposalProvider(widget.plan.id));
      widget.onApplied();
      if (mounted) {
        showInfo(
          context,
          optimizado
              ? 'Propuesta aplicada y presupuesto optimizado. Ya puedes lanzar a Meta.'
              : 'Propuesta aplicada. Revisa la optimización antes de lanzar.',
        );
      }
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final latest = ref.watch(latestProposalProvider(widget.plan.id)).value;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.psychology_alt_outlined),
                const SizedBox(width: 8),
                Expanded(child: Text('Asistente IA', style: t.titleMedium)),
                if (latest != null) _OriginChip(latest),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              latest?.resumen ??
                  'Analiza tu negocio, objetivo y presupuesto, y propone canales, público y '
                      'textos de anuncios.',
              style: t.bodyMedium,
              maxLines: 4,
              overflow: TextOverflow.ellipsis,
            ),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () => context.push('/asistente?plan=${widget.plan.id}'),
                icon: const Icon(Icons.forum_outlined, size: 18),
                label: const Text('Entrevista: cuéntale al agente sobre tu negocio'),
              ),
            ),
            if (_loading) ...[
              const LinearProgressIndicator(),
              const SizedBox(height: 8),
              Text('Pensando la estrategia… (puede tardar unos segundos)', style: t.bodySmall),
            ] else
              Row(
                children: [
                  if (latest != null)
                    Expanded(
                      child: OutlinedButton(
                        onPressed: () => _show(latest),
                        child: const Text('Ver propuesta'),
                      ),
                    ),
                  if (latest != null) const SizedBox(width: 12),
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: _propose,
                      icon: const Icon(Icons.auto_awesome),
                      label: Text(latest == null ? 'Proponer con IA' : 'Nueva propuesta'),
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _OriginChip extends StatelessWidget {
  const _OriginChip(this.p);

  final Proposal p;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Chip(
      visualDensity: VisualDensity.compact,
      side: BorderSide.none,
      backgroundColor: p.esIA ? scheme.primaryContainer : scheme.surfaceContainerHighest,
      label: Text(p.esIA ? 'IA · ${p.modelo}' : 'Plantilla'),
    );
  }
}

class _ProposalSheet extends StatelessWidget {
  const _ProposalSheet({required this.proposal, required this.plan});

  final Proposal proposal;
  final Plan plan;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final p = proposal;
    return DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.85,
      maxChildSize: 0.95,
      builder: (_, controller) => ListView(
        controller: controller,
        padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
        children: [
          Row(
            children: [
              Expanded(child: Text('Propuesta de campaña', style: t.titleLarge)),
              if (p.puntaje != null)
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: Chip(
                    visualDensity: VisualDensity.compact,
                    side: BorderSide.none,
                    avatar: Icon(
                      p.aprobada == true ? Icons.verified_outlined : Icons.rule,
                      size: 18,
                    ),
                    label: Text('Calidad ${p.puntaje!.toStringAsFixed(1)}/10'),
                  ),
                ),
              _OriginChip(p),
            ],
          ),
          const SizedBox(height: 8),
          Text(p.resumen, style: t.bodyMedium),
          const SizedBox(height: 16),
          Text('Canales', style: t.titleMedium),
          for (final c in p.canales)
            Card.outlined(
              margin: const EdgeInsets.only(top: 8),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${canales[c.tipoCanal]} · ${c.porcentaje.toStringAsFixed(0)}% · '
                      '${money(plan.presupuestoTotal * c.porcentaje / 100, plan.moneda)}',
                      style: t.titleSmall,
                    ),
                    if (c.titular.isNotEmpty) Text('Titular: ${c.titular}', style: t.bodyMedium),
                    Text('${objetivos[c.objetivo]} — ${c.justificacion}', style: t.bodySmall),
                    const SizedBox(height: 8),
                    for (final txt in c.textos)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Icon(Icons.format_quote, size: 16),
                            const SizedBox(width: 4),
                            Expanded(child: Text(txt)),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
            ),
          const SizedBox(height: 16),
          Text('Público sugerido', style: t.titleMedium),
          if (p.ubicacionesMeta.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(
                'Segmentación en Meta: ${p.ubicacionesMeta.join(', ')}'
                '${p.interesesMeta.isNotEmpty ? ' · intereses: ${p.interesesMeta.join(', ')}' : ''}'
                '${p.audienciaMax != null ? ' · hasta ${fmtInt(p.audienciaMax)} personas' : ''}',
                style: t.bodySmall,
              ),
            ),
          const SizedBox(height: 4),
          Text('Edad: ${p.edadMin}–${p.edadMax} · ${p.ubicaciones.join(', ')}'),
          if (p.intereses.isNotEmpty)
            Wrap(spacing: 6, children: [for (final i in p.intereses) Chip(label: Text(i))]),
          if (p.recomendaciones.isNotEmpty) ...[
            const SizedBox(height: 16),
            Text('Recomendaciones', style: t.titleMedium),
            for (final r in p.recomendaciones) Text('• $r'),
          ],
          const SizedBox(height: 24),
          if (plan.editable)
            FilledButton.icon(
              onPressed: () => Navigator.pop(context, true),
              icon: const Icon(Icons.check),
              label: const Text('Aplicar propuesta al plan'),
            )
          else
            Text(
              'El plan ya no es editable (estado ${plan.estado}).',
              style: t.bodySmall,
              textAlign: TextAlign.center,
            ),
          if (plan.editable)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                'Reemplaza los canales actuales por los de la propuesta.',
                style: t.bodySmall,
                textAlign: TextAlign.center,
              ),
            ),
        ],
      ),
    );
  }
}
