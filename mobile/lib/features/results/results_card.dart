import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../core/models.dart';
import '../../core/models_adaptive.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Aviso visible en todo plan de demostración.
class SimulationBanner extends StatelessWidget {
  const SimulationBanner({super.key});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      color: scheme.tertiaryContainer,
      child: ListTile(
        leading: Icon(Icons.science_outlined, color: scheme.onTertiaryContainer),
        title: Text(
          'Simulación',
          style: TextStyle(color: scheme.onTertiaryContainer, fontWeight: FontWeight.bold),
        ),
        subtitle: Text(
          'Campaña de ejemplo con métricas simuladas para ver cómo aprende el agente. '
          'No se publica en Meta ni gasta dinero. Tus campañas reales usan métricas reales.',
          style: TextStyle(color: scheme.onTertiaryContainer),
        ),
      ),
    );
  }
}

/// Resultados: totales, resultados por día, por anuncio y la predicción del agente.
class ResultsCard extends ConsumerWidget {
  const ResultsCard({required this.plan, super.key});

  final Plan plan;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final async = ref.watch(resultsProvider(plan.id));
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.bar_chart),
                const SizedBox(width: 8),
                Expanded(child: Text('Resultados', style: t.titleMedium)),
                if (async.value?.simulado ?? false)
                  const Chip(
                    visualDensity: VisualDensity.compact,
                    label: Text('Simulación'),
                    avatar: Icon(Icons.science_outlined, size: 16),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            async.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text('No se pudo cargar: $e', style: t.bodySmall),
              data: (r) => r.vacio
                  ? Text(
                      'Aún no hay métricas. Meta las entrega unas horas después de activar '
                      'las campañas; se actualizan cada hora.',
                      style: t.bodyMedium,
                    )
                  : _Contenido(r: r, moneda: plan.moneda),
            ),
          ],
        ),
      ),
    );
  }
}

class _Contenido extends StatelessWidget {
  const _Contenido({required this.r, required this.moneda});

  final PlanResults r;
  final String moneda;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final tot = r.totales!;
    final cpr = tot.resultados > 0 ? tot.gasto / tot.resultados : null;
    final p = r.prediccion;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            _Kpi('Gasto', money(tot.gasto, moneda)),
            _Kpi('Resultados', '${tot.resultados}'),
            _Kpi('Costo por resultado', cpr == null ? '—' : money(cpr, moneda)),
            _Kpi('Impresiones', NumberFormat.compact(locale: 'es').format(tot.impresiones)),
          ],
        ),
        const SizedBox(height: 16),
        Text('Resultados por día', style: t.titleSmall),
        const SizedBox(height: 8),
        _BarChart(dias: r.dias),
        if (p != null) ...[
          const SizedBox(height: 16),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: Theme.of(context).colorScheme.secondaryContainer,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              children: [
                const Icon(Icons.trending_up),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    'Predicción al cierre: unos ${p.esperados} resultados '
                    '(entre ${p.minimo} y ${p.maximo}).',
                    style: t.bodyMedium,
                  ),
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: 16),
        Text('Por anuncio', style: t.titleSmall),
        for (final a in r.anuncios)
          ListTile(
            contentPadding: EdgeInsets.zero,
            dense: true,
            title: Text('${canales[a.tipoCanal] ?? a.tipoCanal} · variante ${a.variante}'),
            subtitle: Text(
              '${a.resultados} resultados · CTR ${(a.ctr * 100).toStringAsFixed(2)} % · '
              '${money(a.gasto, moneda)}',
            ),
            trailing: Text(
              a.costoPorResultado == null ? '—' : money(a.costoPorResultado!, moneda),
              style: t.labelLarge,
            ),
          ),
      ],
    );
  }
}

class _Kpi extends StatelessWidget {
  const _Kpi(this.label, this.value);

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Container(
      width: 150,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: t.bodySmall),
          const SizedBox(height: 4),
          Text(value, style: t.titleMedium),
        ],
      ),
    );
  }
}

/// Barras simples sin dependencias: altura proporcional a los resultados del día.
class _BarChart extends StatelessWidget {
  const _BarChart({required this.dias});

  final List<DailyResult> dias;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final maxR = dias.fold<int>(1, (m, d) => d.resultados > m ? d.resultados : m);
    return SizedBox(
      height: 120,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          for (final d in dias)
            Expanded(
              child: Tooltip(
                message: '${DateFormat('dd/MM').format(d.fecha)}: ${d.resultados}',
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 1.5),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      Container(
                        height: 4 + 96 * d.resultados / maxR,
                        decoration: BoxDecoration(
                          color: scheme.primary,
                          borderRadius: const BorderRadius.vertical(top: Radius.circular(3)),
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        DateFormat('d').format(d.fecha),
                        style: Theme.of(context).textTheme.labelSmall,
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// Historial: qué hizo el agente y por qué.
class DecisionsCard extends ConsumerWidget {
  const DecisionsCard({required this.plan, super.key});

  final Plan plan;

  static const _iconos = {
    'REDISTRIBUIR': Icons.swap_horiz,
    'MANTENER': Icons.check_circle_outline,
    'PAUSAR_VARIANTE': Icons.pause_circle_outline,
    'PREDICCION': Icons.trending_up,
    'APRENDIZAJE': Icons.school_outlined,
  };

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final async = ref.watch(decisionsProvider(plan.id));
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.psychology_outlined),
                const SizedBox(width: 8),
                Text('Qué hizo el agente y por qué', style: t.titleMedium),
              ],
            ),
            const SizedBox(height: 8),
            async.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text('No se pudo cargar: $e', style: t.bodySmall),
              data: (list) => list.isEmpty
                  ? Text(
                      'El agente revisa las métricas una vez al día y anotará aquí cada decisión.',
                      style: t.bodyMedium,
                    )
                  : Column(
                      children: [
                        for (final d in list)
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            leading: Icon(_iconos[d.tipo] ?? Icons.bolt),
                            title: Text('${decisionTitulos[d.tipo] ?? d.tipo} · ${fmtDate(d.dia)}'),
                            subtitle: Text(d.motivo),
                            isThreeLine: true,
                          ),
                      ],
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
