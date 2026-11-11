import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../core/models_ai.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Dashboard de uso y consumo: solicitudes de IA, tokens, costo (US$ y S/), latencia,
/// errores/respaldos y actividad de la plataforma (optimizaciones y lanzamientos).
class UsagePage extends ConsumerWidget {
  const UsagePage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final usage = ref.watch(usageProvider);
    final days = ref.watch(usageRangeProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Uso y consumo')),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(usageProvider.future),
        child: ListView(
          padding: const EdgeInsets.all(12),
          children: [
            Center(
              child: SegmentedButton<int>(
                segments: const [
                  ButtonSegment(value: 7, label: Text('7 días')),
                  ButtonSegment(value: 30, label: Text('30 días')),
                  ButtonSegment(value: 90, label: Text('90 días')),
                ],
                selected: {days},
                onSelectionChanged: (s) => ref.read(usageRangeProvider.notifier).set(s.first),
              ),
            ),
            const SizedBox(height: 12),
            ...usage.when(
              loading: () => [const SizedBox(height: 200, child: WakingIndicator())],
              error: (e, _) => [ErrorRetry(error: e, onRetry: () => ref.invalidate(usageProvider))],
              data: (u) => _content(context, u),
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _content(BuildContext context, Usage u) {
    final t = Theme.of(context).textTheme;
    final p95 = u.latenciaP95;
    return [
      GridView.count(
        crossAxisCount: 2,
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        childAspectRatio: 1.7,
        mainAxisSpacing: 8,
        crossAxisSpacing: 8,
        children: [
          _Stat('Costo IA', money(u.costoPen, 'PEN'), 'US\$ ${u.costoUsd.toStringAsFixed(4)}'),
          _Stat('Solicitudes IA', fmtInt(u.solicitudes), '${u.desdeCache} desde caché'),
          _Stat(
            'Tokens',
            fmtInt(u.tokensEntrada + u.tokensSalida),
            'entrada ${fmtInt(u.tokensEntrada)} · salida ${fmtInt(u.tokensSalida)}',
          ),
          _Stat(
            'Latencia p95',
            p95 == null ? '—' : '${(p95 / 1000).toStringAsFixed(1)} s',
            'tiempo de respuesta del asistente',
          ),
          _Stat(
            'Errores / respaldos',
            '${u.errores} / ${u.respaldos}',
            'respaldo = propuesta por plantilla',
          ),
          _Stat(
            'Plataforma',
            '${u.optimizaciones} optim.',
            '${u.lanzamientos} lanzamientos a Meta',
          ),
        ],
      ),
      const SizedBox(height: 16),
      Text('Solicitudes por día', style: t.titleMedium),
      const SizedBox(height: 8),
      _DailyBars(days: u.porDia),
      const SizedBox(height: 16),
      Text('Por modelo y estado', style: t.titleMedium),
      if (u.porModelo.isEmpty)
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 12),
          child: Text('Sin uso del asistente en este periodo.'),
        ),
      for (final r in u.porModelo)
        ListTile(
          contentPadding: EdgeInsets.zero,
          dense: true,
          title: Text('${r.modelo} · ${r.estado}'),
          subtitle: Text('${r.solicitudes} solicitudes · ${fmtInt(r.tokens)} tokens'),
          trailing: Text('US\$ ${r.costoUsd.toStringAsFixed(4)}'),
        ),
    ];
  }
}

class _Stat extends StatelessWidget {
  const _Stat(this.title, this.value, this.caption);

  final String title;
  final String value;
  final String caption;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Text(title, style: t.labelMedium),
            const SizedBox(height: 4),
            FittedBox(child: Text(value, style: t.titleLarge)),
            Text(caption, style: t.bodySmall, maxLines: 2, overflow: TextOverflow.ellipsis),
          ],
        ),
      ),
    );
  }
}

/// Barras simples por día (sin dependencias de gráficos).
class _DailyBars extends StatelessWidget {
  const _DailyBars({required this.days});

  final List<UsageDay> days;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    if (days.isEmpty) {
      return const SizedBox(height: 60, child: Center(child: Text('Sin datos en el periodo')));
    }
    final maxV = days.map((d) => d.solicitudes).reduce(math.max).clamp(1, 1 << 30);
    final fmt = DateFormat('dd/MM');
    return SizedBox(
      height: 140,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          for (final d in days)
            Expanded(
              child: Tooltip(
                message:
                    '${fmt.format(d.fecha)}: ${d.solicitudes} solicitudes, '
                    '${fmtInt(d.tokens)} tokens',
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 2),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      Container(
                        height: 110 * d.solicitudes / maxV,
                        decoration: BoxDecoration(
                          color: scheme.primary,
                          borderRadius: BorderRadius.circular(3),
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(fmt.format(d.fecha), style: const TextStyle(fontSize: 9)),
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
