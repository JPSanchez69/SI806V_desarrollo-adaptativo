import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/models.dart';
import '../../core/models_ai.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Tarjeta "Anuncios": foto, destino del clic y acceso a la vista previa.
class AdsCard extends ConsumerStatefulWidget {
  const AdsCard({required this.plan, super.key});

  final Plan plan;

  @override
  ConsumerState<AdsCard> createState() => _AdsCardState();
}

class _AdsCardState extends ConsumerState<AdsCard> {
  bool _busy = false;

  Future<void> _pick(ImageSource source) async {
    final file = await ImagePicker().pickImage(
      source: source,
      maxWidth: 1440,
      maxHeight: 1440,
      imageQuality: 85,
    );
    if (file == null) return;
    setState(() => _busy = true);
    try {
      final bytes = await file.readAsBytes();
      await ref.read(apiProvider).uploadAdImage(widget.plan.id, bytes: bytes, filename: file.name);
      ref.invalidate(creativesProvider(widget.plan.id));
      if (mounted) showInfo(context, 'Foto subida a tu biblioteca de anuncios de Meta.');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _generar() async {
    setState(() => _busy = true);
    try {
      await ref.read(apiProvider).generateAdImage(widget.plan.id);
      ref.invalidate(creativesProvider(widget.plan.id));
      if (mounted) showInfo(context, 'Imagen generada y revisada por el agente.');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _usar(String id) async {
    setState(() => _busy = true);
    try {
      await ref.read(apiProvider).useAdImage(widget.plan.id, id);
      ref.invalidate(creativesProvider(widget.plan.id));
      if (mounted) showInfo(context, 'Imagen elegida para tus anuncios.');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _destino(String tipo) async {
    if (tipo == 'LANDING') {
      setState(() => _busy = true);
      try {
        final l = await ref.read(apiProvider).publishLanding(widget.plan.id);
        ref.invalidate(creativesProvider(widget.plan.id));
        if (mounted) {
          Clipboard.setData(ClipboardData(text: l.url ?? ''));
          showInfo(context, 'Landing publicada (enlace copiado): ${l.url}');
        }
      } catch (e) {
        if (mounted) showError(context, e);
      } finally {
        if (mounted) setState(() => _busy = false);
      }
      return;
    }
    String? url;
    if (tipo == 'WEB') {
      final ctrl = TextEditingController(text: 'https://');
      url = await showDialog<String>(
        context: context,
        builder: (c) => AlertDialog(
          title: const Text('Sitio web del negocio'),
          content: TextField(
            controller: ctrl,
            keyboardType: TextInputType.url,
            decoration: const InputDecoration(hintText: 'https://minegocio.pe'),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancelar')),
            FilledButton(
              onPressed: () => Navigator.pop(c, ctrl.text.trim()),
              child: const Text('Guardar'),
            ),
          ],
        ),
      );
      if (url == null) return;
    }
    try {
      await ref.read(apiProvider).setAdDestination(widget.plan.id, tipo: tipo, url: url);
      ref.invalidate(creativesProvider(widget.plan.id));
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final prev = ref.watch(creativesProvider(widget.plan.id));
    final c = prev.value;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.photo_library_outlined),
                const SizedBox(width: 8),
                Expanded(child: Text('Anuncios', style: t.titleMedium)),
                if (c != null)
                  Chip(
                    visualDensity: VisualDensity.compact,
                    side: BorderSide.none,
                    avatar: Icon(
                      c.listo ? Icons.check_circle_outline : Icons.pending_outlined,
                      size: 18,
                    ),
                    label: Text(c.listo ? 'Listos' : 'Incompletos'),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            if (prev.isLoading) const LinearProgressIndicator(),
            if (c != null) ...[
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: SizedBox(
                      width: 96,
                      height: 96,
                      child: c.imagenUrl != null && c.imagenUrl!.isNotEmpty
                          ? Image.network(c.imagenUrl!, fit: BoxFit.cover)
                          : Container(
                              color: Theme.of(context).colorScheme.surfaceContainerHighest,
                              child: const Icon(Icons.image_outlined, size: 40),
                            ),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${c.anuncios.length} anuncio(s) con los textos del agente',
                          style: t.bodyMedium,
                        ),
                        const SizedBox(height: 4),
                        Text(
                          'Destino: ${switch (c.destinoTipo) {
                            'WEB' => 'sitio web',
                            'LANDING' => 'landing de AdaptAds',
                            _ => 'WhatsApp',
                          }}'
                          '${c.destinoUrl != null ? '\n${c.destinoUrl}' : ' (sin configurar)'}',
                          style: t.bodySmall,
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              for (final f in c.faltan)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    '• $f',
                    style: t.bodySmall?.copyWith(color: Theme.of(context).colorScheme.error),
                  ),
                ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  OutlinedButton.icon(
                    onPressed: _busy ? null : () => _pick(ImageSource.camera),
                    icon: const Icon(Icons.photo_camera_outlined),
                    label: const Text('Tomar foto'),
                  ),
                  OutlinedButton.icon(
                    onPressed: _busy ? null : () => _pick(ImageSource.gallery),
                    icon: const Icon(Icons.collections_outlined),
                    label: const Text('Galería'),
                  ),
                  if (c.iaDisponible)
                    OutlinedButton.icon(
                      onPressed: _busy ? null : _generar,
                      icon: const Icon(Icons.auto_awesome_outlined),
                      label: const Text('Generar con IA'),
                    ),
                  PopupMenuButton<String>(
                    onSelected: _destino,
                    itemBuilder: (_) => const [
                      PopupMenuItem(
                        value: 'LANDING',
                        child: Text('Destino: landing de AdaptAds (recomendado)'),
                      ),
                      PopupMenuItem(
                        value: 'WHATSAPP',
                        child: Text('Destino: WhatsApp del negocio'),
                      ),
                      PopupMenuItem(value: 'WEB', child: Text('Destino: sitio web')),
                    ],
                    child: const Chip(avatar: Icon(Icons.link, size: 18), label: Text('Destino')),
                  ),
                  FilledButton.tonalIcon(
                    onPressed: c.anuncios.isEmpty
                        ? null
                        : () => Navigator.of(context).push(
                            MaterialPageRoute<void>(builder: (_) => AdsPreviewPage(preview: c)),
                          ),
                    icon: const Icon(Icons.visibility_outlined),
                    label: const Text('Vista previa'),
                  ),
                ],
              ),
              if (c.iaCandidatas.isNotEmpty) ...[
                const SizedBox(height: 12),
                Text('Imágenes generadas con IA', style: t.titleSmall),
                const SizedBox(height: 6),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final x in c.iaCandidatas)
                      SizedBox(
                        width: 112,
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            ClipRRect(
                              borderRadius: BorderRadius.circular(8),
                              child: AspectRatio(
                                aspectRatio: 1,
                                child: Image.network(
                                  x.url,
                                  fit: BoxFit.cover,
                                  errorBuilder: (_, _, _) => Container(
                                    color: Theme.of(context).colorScheme.surfaceContainerHighest,
                                    child: const Icon(Icons.broken_image_outlined),
                                  ),
                                ),
                              ),
                            ),
                            TextButton(
                              onPressed: _busy ? null : () => _usar(x.id),
                              child: FittedBox(
                                fit: BoxFit.scaleDown,
                                child: Text(
                                  x.puntaje == null
                                      ? 'Usar esta'
                                      : 'Usar (${x.puntaje!.toStringAsFixed(0)}/10)',
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ],
              if (_busy)
                const Padding(padding: EdgeInsets.only(top: 8), child: LinearProgressIndicator()),
            ],
            if (prev.hasError) Text('No se pudo cargar: ${prev.error}', style: t.bodySmall),
          ],
        ),
      ),
    );
  }
}

/// Vista previa estilo feed (Facebook/Instagram) de cada anuncio que se creará.
class AdsPreviewPage extends StatelessWidget {
  const AdsPreviewPage({required this.preview, super.key});

  final CreativesPreview preview;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Vista previa de anuncios')),
      body: ListView.separated(
        padding: const EdgeInsets.all(12),
        itemCount: preview.anuncios.length,
        separatorBuilder: (_, _) => const SizedBox(height: 12),
        itemBuilder: (_, i) {
          final a = preview.anuncios[i];
          return Card(
            clipBehavior: Clip.antiAlias,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                ListTile(
                  leading: CircleAvatar(
                    child: Text(preview.pagina.isNotEmpty ? preview.pagina[0] : 'A'),
                  ),
                  title: Text(preview.pagina),
                  subtitle: Text(
                    '${canales[a.tipoCanal] ?? a.tipoCanal} · Publicidad · variante ${a.variante}',
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: Text(a.texto, style: t.bodyMedium),
                ),
                const SizedBox(height: 8),
                AspectRatio(
                  aspectRatio: 1,
                  child: preview.imagenUrl != null && preview.imagenUrl!.isNotEmpty
                      ? Image.network(preview.imagenUrl!, fit: BoxFit.cover)
                      : Container(
                          color: scheme.surfaceContainerHighest,
                          child: const Center(child: Text('Sube una foto para ver el anuncio')),
                        ),
                ),
                Container(
                  color: scheme.surfaceContainerHigh,
                  padding: const EdgeInsets.all(12),
                  child: Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              a.titular.isEmpty ? preview.pagina : a.titular,
                              style: t.titleSmall,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                            ),
                            if (a.descripcion.isNotEmpty)
                              Text(
                                a.descripcion,
                                style: t.bodySmall,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      FilledButton.tonal(
                        onPressed: null,
                        child: Text(ctaEtiquetas[a.cta] ?? a.cta),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}
