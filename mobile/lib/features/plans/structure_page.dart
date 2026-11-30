import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Estructura de la campaña para REVISAR antes y después de lanzar:
/// Campaña → Conjunto de anuncios (público, ubicaciones, presupuesto, fechas) → Anuncios.
class CampaignStructurePage extends ConsumerWidget {
  const CampaignStructurePage({required this.planId, super.key});

  final String planId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final async = ref.watch(structureProvider(planId));
    return Scaffold(
      appBar: AppBar(title: const Text('Estructura de la campaña')),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(structureProvider(planId).future),
        child: async.when(
          loading: () => const WakingIndicator(),
          error: (e, _) => ListView(
            children: [
              ErrorRetry(error: e, onRetry: () => ref.invalidate(structureProvider(planId))),
            ],
          ),
          data: (e) => _Contenido(e: e),
        ),
      ),
    );
  }
}

class _Contenido extends StatelessWidget {
  const _Contenido({required this.e});

  final Map<String, dynamic> e;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    final lanzado = e['lanzado'] == true;
    final avisos = ((e['avisos'] as List?) ?? const []).cast<String>();
    final campanas = ((e['campanas'] as List?) ?? const []).cast<Map<String, dynamic>>();
    final url = e['ads_manager_url'] as String?;
    return ListView(
      padding: const EdgeInsets.all(12),
      children: [
        Card(
          color: lanzado ? scheme.secondaryContainer : scheme.surfaceContainerHighest,
          child: ListTile(
            leading: Icon(lanzado ? Icons.cloud_done_outlined : Icons.preview_outlined),
            title: Text(lanzado ? 'Creada en Meta' : 'Vista previa (aún no se lanza)'),
            subtitle: Text(
              lanzado
                  ? 'IDs y estado leídos de Meta. Revísala también en el Administrador de anuncios.'
                  : 'Así se creará en Meta cuando lances: todo empieza en PAUSA.',
            ),
          ),
        ),
        if (url != null)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: OutlinedButton.icon(
              icon: const Icon(Icons.open_in_new),
              label: const Text('Copiar enlace del Administrador de anuncios'),
              onPressed: () {
                Clipboard.setData(ClipboardData(text: url));
                showInfo(context, 'Enlace copiado: ábrelo en el navegador.');
              },
            ),
          ),
        for (final a in avisos)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline, size: 18, color: scheme.error),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(a, style: t.bodySmall?.copyWith(color: scheme.error)),
                ),
              ],
            ),
          ),
        if (campanas.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Text('El plan aún no tiene canales de Facebook o Instagram.'),
          ),
        for (final c in campanas) ...[const SizedBox(height: 12), _Campana(c: c)],
      ],
    );
  }
}

class _Campana extends StatelessWidget {
  const _Campana({required this.c});

  final Map<String, dynamic> c;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final cj = (c['conjunto'] as Map).cast<String, dynamic>();
    final anuncios = ((c['anuncios'] as List?) ?? const []).cast<Map<String, dynamic>>();
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _Nivel(
              icono: Icons.campaign_outlined,
              nivel: 'Campaña · ${canales[c['tipo_canal']] ?? c['tipo_canal']}',
              titulo: c['nombre'] as String,
              estado: c['estado'] as String?,
              metaId: c['meta_id'] as String?,
            ),
            _Dato('Objetivo', c['objetivo_texto'] as String?),
            if (c['error'] != null)
              Text(
                c['error'] as String,
                style: t.bodySmall?.copyWith(color: Theme.of(context).colorScheme.error),
              ),
            const Divider(height: 24),
            _Conjunto(cj: cj),
            const Divider(height: 24),
            Text('Anuncios (${anuncios.length})', style: t.titleSmall),
            for (final a in anuncios) _Anuncio(a: a),
          ],
        ),
      ),
    );
  }
}

class _Conjunto extends StatelessWidget {
  const _Conjunto({required this.cj});

  final Map<String, dynamic> cj;

  String _fecha(Object? iso) {
    if (iso == null) return '—';
    return DateFormat('dd/MM/yyyy').format(DateTime.parse(iso as String).toLocal());
  }

  @override
  Widget build(BuildContext context) {
    final p = (cj['presupuesto'] as Map).cast<String, dynamic>();
    final au = (cj['audiencia'] as Map).cast<String, dynamic>();
    final ubic = ((au['ubicaciones'] as List?) ?? const []).cast<String>();
    final intereses = ((au['intereses'] as List?) ?? const []).cast<String>();
    final posiciones = ((cj['ubicaciones_anuncio'] as List?) ?? const []).cast<String>();
    final monto = double.parse(p['monto'].toString());
    final estimada = au['audiencia_estimada'];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _Nivel(
          icono: Icons.groups_outlined,
          nivel: 'Conjunto de anuncios',
          titulo: cj['nombre'] as String,
          estado: cj['estado'] as String?,
          metaId: cj['meta_id'] as String?,
        ),
        _Dato(
          p['tipo'] == 'DIARIO' ? 'Presupuesto diario' : 'Presupuesto total',
          money(monto, p['moneda'] as String? ?? 'PEN'),
        ),
        _Dato('Fechas', '${_fecha(cj['inicio'])} – ${_fecha(cj['fin'])}'),
        _Dato('Optimización', cj['optimizacion_texto'] as String?),
        _Dato('Cobro', cj['cobro'] as String?),
        const SizedBox(height: 8),
        Text('Público', style: Theme.of(context).textTheme.labelLarge),
        _Dato(
          'Ubicaciones',
          ubic.isNotEmpty ? ubic.join(', ') : (au['pais'] as String? ?? 'País completo'),
        ),
        _Dato('Edades', '${au['edad_min']} a ${au['edad_max']} años'),
        _Dato('Intereses', intereses.isEmpty ? 'Sin intereses (público amplio)' : null),
        if (intereses.isNotEmpty) _Chips(intereses),
        if (estimada != null) _Dato('Tamaño estimado', '$estimada'),
        _Dato('Ampliación automática de Meta', 'Desactivada (se respeta este público)'),
        const SizedBox(height: 8),
        Text('Dónde se muestran', style: Theme.of(context).textTheme.labelLarge),
        _Chips(posiciones),
      ],
    );
  }
}

class _Anuncio extends StatelessWidget {
  const _Anuncio({required this.a});

  final Map<String, dynamic> a;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final img = a['imagen_url'] as String?;
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _Nivel(
            icono: Icons.article_outlined,
            nivel: 'Anuncio',
            titulo: 'Variante ${a['variante']}',
            estado: a['estado'] as String?,
            metaId: a['meta_id'] as String?,
          ),
          if (img != null && img.isNotEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: AspectRatio(
                  aspectRatio: 1.91,
                  child: Image.network(
                    img,
                    fit: BoxFit.cover,
                    errorBuilder: (_, _, _) => const SizedBox.shrink(),
                  ),
                ),
              ),
            ),
          _Dato('Texto', a['texto'] as String?),
          _Dato('Titular', a['titular'] as String?),
          _Dato('Descripción', a['descripcion'] as String?),
          _Dato('Botón', a['cta_texto'] as String?),
          if (a['destino'] != null)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: SelectableText('Destino: ${a['destino']}', style: t.bodySmall),
            ),
        ],
      ),
    );
  }
}

class _Nivel extends StatelessWidget {
  const _Nivel({
    required this.icono,
    required this.nivel,
    required this.titulo,
    this.estado,
    this.metaId,
  });

  final IconData icono;
  final String nivel;
  final String titulo;
  final String? estado;
  final String? metaId;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(icono, size: 18),
              const SizedBox(width: 6),
              Expanded(child: Text(nivel, style: t.labelLarge)),
            ],
          ),
          const SizedBox(height: 2),
          Text(titulo, style: t.titleSmall),
          const SizedBox(height: 4),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: [
              if (estado != null) EstadoChip(estado!),
              if (metaId != null)
                Chip(
                  visualDensity: VisualDensity.compact,
                  label: Text('ID $metaId', overflow: TextOverflow.ellipsis),
                ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Dato extends StatelessWidget {
  const _Dato(this.etiqueta, this.valor);

  final String etiqueta;
  final String? valor;

  @override
  Widget build(BuildContext context) {
    if (valor == null || valor!.isEmpty) {
      return const SizedBox.shrink();
    }
    final t = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Text.rich(
        TextSpan(
          children: [
            TextSpan(
              text: '$etiqueta: ',
              style: t.bodySmall?.copyWith(fontWeight: FontWeight.w600),
            ),
            TextSpan(text: valor, style: t.bodySmall),
          ],
        ),
      ),
    );
  }
}

class _Chips extends StatelessWidget {
  const _Chips(this.items);

  final List<String> items;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 4),
    child: Wrap(
      spacing: 6,
      runSpacing: 4,
      children: [
        for (final i in items)
          Chip(
            visualDensity: VisualDensity.compact,
            label: Text(i, overflow: TextOverflow.ellipsis),
          ),
      ],
    ),
  );
}
