import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

class PlansPage extends ConsumerWidget {
  const PlansPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider);

    return me.when(
      loading: () => const Scaffold(body: WakingIndicator()),
      error: (e, _) => Scaffold(
        appBar: AppBar(title: const Text('AdaptAds'), actions: [_LogoutButton()]),
        body: ErrorRetry(error: e, onRetry: () => ref.invalidate(meProvider)),
      ),
      data: (me) {
        if (me.organizaciones.isEmpty) {
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (context.mounted) context.go('/onboarding');
          });
          return const Scaffold(body: Center(child: CircularProgressIndicator()));
        }
        return _PlansScaffold(me: me);
      },
    );
  }
}

class _LogoutButton extends ConsumerWidget {
  @override
  Widget build(BuildContext context, WidgetRef ref) => IconButton(
    tooltip: 'Cerrar sesión',
    icon: const Icon(Icons.logout),
    onPressed: () async {
      await ref.read(supabaseProvider).auth.signOut();
      ref.read(selectedOrgProvider.notifier).select(null);
    },
  );
}

class _PlansScaffold extends ConsumerWidget {
  const _PlansScaffold({required this.me});

  final Me me;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final org = ref.watch(currentOrgProvider);
    final plans = ref.watch(plansProvider);

    return Scaffold(
      appBar: AppBar(
        title: me.organizaciones.length > 1
            ? DropdownButtonHideUnderline(
                child: DropdownButton<String>(
                  isExpanded: true,
                  value: org?.id,
                  items: [
                    for (final o in me.organizaciones)
                      DropdownMenuItem(
                        value: o.id,
                        child: Text(o.nombre, overflow: TextOverflow.ellipsis),
                      ),
                  ],
                  onChanged: (id) => ref.read(selectedOrgProvider.notifier).select(id),
                ),
              )
            : Text(org?.nombre ?? 'AdaptAds'),
        actions: [
          IconButton(
            tooltip: 'Ver demostración del ciclo adaptativo',
            icon: const Icon(Icons.science_outlined),
            onPressed: () => _openDemo(context, ref),
          ),
          IconButton(
            tooltip: 'Mi negocio (WhatsApp Business)',
            icon: const Icon(Icons.storefront_outlined),
            onPressed: () => context.push('/negocio'),
          ),
          IconButton(
            tooltip: 'Uso y consumo',
            icon: const Icon(Icons.insights_outlined),
            onPressed: () => context.push('/uso'),
          ),
          _LogoutButton(),
        ],
      ),
      floatingActionButton: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          FloatingActionButton.small(
            heroTag: 'manual',
            tooltip: 'Crear plan manualmente',
            onPressed: () => context.push('/planes/nuevo'),
            child: const Icon(Icons.edit_note),
          ),
          const SizedBox(height: 12),
          FloatingActionButton.extended(
            heroTag: 'asistente',
            onPressed: () => context.push('/asistente'),
            icon: const Icon(Icons.psychology_alt_outlined),
            label: const Text('Crear con asistente'),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(plansProvider.future),
        child: plans.when(
          loading: () => const WakingIndicator(),
          error: (e, _) => ListView(
            children: [ErrorRetry(error: e, onRetry: () => ref.invalidate(plansProvider))],
          ),
          data: (list) => list.isEmpty
              ? ListView(
                  children: const [
                    SizedBox(height: 120),
                    Icon(Icons.campaign_outlined, size: 64),
                    SizedBox(height: 12),
                    Center(
                      child: Text(
                        'Aún no tienes planes.\nCrea el primero con "Nuevo plan".',
                        textAlign: TextAlign.center,
                      ),
                    ),
                  ],
                )
              : ListView.separated(
                  padding: const EdgeInsets.fromLTRB(12, 12, 12, 96),
                  itemCount: list.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 8),
                  itemBuilder: (_, i) => _PlanCard(plan: list[i]),
                ),
        ),
      ),
    );
  }
}

Future<void> _openDemo(BuildContext context, WidgetRef ref) async {
  try {
    showInfo(context, 'Preparando la demostración…');
    final demo = await ref.read(apiProvider).createDemo();
    ref.invalidate(plansProvider);
    if (context.mounted) context.push('/planes/${demo.id}');
  } catch (e) {
    if (context.mounted) showError(context, e);
  }
}

class _PlanCard extends StatelessWidget {
  const _PlanCard({required this.plan});

  final Plan plan;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final ratio = plan.presupuestoTotal == 0
        ? 0.0
        : plan.presupuestoAsignado / plan.presupuestoTotal;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => context.push('/planes/${plan.id}'),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(plan.nombre, style: theme.textTheme.titleMedium),
              const SizedBox(height: 6),
              // Etiquetas en una línea que se acomoda: con letra grande bajan de renglón.
              Wrap(
                spacing: 6,
                runSpacing: 4,
                children: [
                  EstadoChip(plan.estado),
                  if (plan.esDemo)
                    const Chip(
                      visualDensity: VisualDensity.compact,
                      avatar: Icon(Icons.science_outlined, size: 16),
                      label: Text('Simulación'),
                    ),
                ],
              ),
              const SizedBox(height: 4),
              Text(
                '${objetivos[plan.objetivo]} · ${fmtDate(plan.fechaInicio)} – ${fmtDate(plan.fechaFin)} · '
                '${plan.totalCanales} canal(es)',
                style: theme.textTheme.bodySmall,
              ),
              const SizedBox(height: 12),
              LinearProgressIndicator(
                value: ratio.clamp(0, 1).toDouble(),
                minHeight: 6,
                borderRadius: BorderRadius.circular(3),
              ),
              const SizedBox(height: 6),
              Text(
                '${money(plan.presupuestoAsignado, plan.moneda)} asignado de ${money(plan.presupuestoTotal, plan.moneda)}',
                style: theme.textTheme.bodySmall,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
