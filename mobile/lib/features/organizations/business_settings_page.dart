import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/config.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Normaliza a formato internacional para wa.me (Perú: 9 dígitos que empiezan en 9 → 51…).
String? normalizarWhatsapp(String raw) {
  final d = raw.replaceAll(RegExp(r'[^0-9]'), '');
  if (d.isEmpty) return null;
  if (d.length == 9 && d.startsWith('9')) return '51$d';
  if (d.length >= 8 && d.length <= 15) return d;
  return null;
}

/// "Mi negocio": WhatsApp Business del negocio (destino de los anuncios) y enlaces legales.
class BusinessSettingsPage extends ConsumerStatefulWidget {
  const BusinessSettingsPage({super.key});

  @override
  ConsumerState<BusinessSettingsPage> createState() => _BusinessSettingsPageState();
}

class _BusinessSettingsPageState extends ConsumerState<BusinessSettingsPage> {
  final _ctrl = TextEditingController();
  bool _saving = false;
  String? _loadedFor;

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final org = ref.read(currentOrgProvider);
    if (org == null) return;
    final numero = _ctrl.text.trim().isEmpty ? null : normalizarWhatsapp(_ctrl.text);
    if (_ctrl.text.trim().isNotEmpty && numero == null) {
      showInfo(context, 'Número no válido: usa 9 dígitos (ej. 987654321) o el formato +51…');
      return;
    }
    setState(() => _saving = true);
    try {
      await ref.read(apiProvider).updateOrganization(org, whatsapp: numero);
      ref.invalidate(meProvider);
      if (mounted) showInfo(context, 'WhatsApp del negocio guardado.');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final org = ref.watch(currentOrgProvider);
    if (org != null && _loadedFor != org.id) {
      _loadedFor = org.id;
      _ctrl.text = org.whatsapp ?? '';
    }
    final numero = normalizarWhatsapp(_ctrl.text);
    final link = numero == null ? null : 'https://wa.me/$numero';
    return Scaffold(
      appBar: AppBar(title: const Text('Mi negocio')),
      body: org == null
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Text(org.nombre, style: t.headlineSmall),
                const SizedBox(height: 16),
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            const Icon(Icons.chat_outlined),
                            const SizedBox(width: 8),
                            Expanded(child: Text('WhatsApp Business', style: t.titleMedium)),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Text(
                          'Los anuncios con el botón "Enviar mensaje" llevan a este número. '
                          'Meta solo los acepta si es una cuenta de WhatsApp Business conectada '
                          'a tu página de Facebook.',
                          style: t.bodyMedium,
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: _ctrl,
                          enabled: org.puedeEditar,
                          keyboardType: TextInputType.phone,
                          decoration: const InputDecoration(
                            labelText: 'Número de WhatsApp Business',
                            hintText: '987654321',
                            prefixIcon: Icon(Icons.phone_outlined),
                          ),
                          onChanged: (_) => setState(() {}),
                        ),
                        if (link != null) ...[
                          const SizedBox(height: 8),
                          InkWell(
                            onTap: () {
                              Clipboard.setData(ClipboardData(text: link));
                              showInfo(context, 'Enlace copiado: ábrelo para probarlo.');
                            },
                            child: Row(
                              children: [
                                const Icon(Icons.link, size: 18),
                                const SizedBox(width: 6),
                                Flexible(
                                  child: Text(
                                    link,
                                    style: t.bodySmall,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                                const SizedBox(width: 6),
                                const Icon(Icons.copy, size: 16),
                              ],
                            ),
                          ),
                        ],
                        const SizedBox(height: 12),
                        FilledButton.icon(
                          onPressed: (_saving || !org.puedeEditar) ? null : _save,
                          icon: const Icon(Icons.save_outlined),
                          label: Text(_saving ? 'Guardando…' : 'Guardar'),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 12),
                const _PasosWhatsapp(),
                const SizedBox(height: 12),
                Card(
                  child: Column(
                    children: [
                      ListTile(
                        leading: const Icon(Icons.privacy_tip_outlined),
                        title: const Text('Política de privacidad'),
                        subtitle: Text('${AppConfig.apiUrl}/privacidad'),
                        onTap: () => _copiar(context, '${AppConfig.apiUrl}/privacidad'),
                      ),
                      ListTile(
                        leading: const Icon(Icons.delete_outline),
                        title: const Text('Eliminación de datos'),
                        subtitle: Text('${AppConfig.apiUrl}/eliminacion-de-datos'),
                        onTap: () => _copiar(context, '${AppConfig.apiUrl}/eliminacion-de-datos'),
                      ),
                    ],
                  ),
                ),
              ],
            ),
    );
  }

  void _copiar(BuildContext context, String url) {
    Clipboard.setData(ClipboardData(text: url));
    showInfo(context, 'Enlace copiado.');
  }
}

class _PasosWhatsapp extends StatelessWidget {
  const _PasosWhatsapp();

  static const _pasos = [
    'Instala WhatsApp Business en el celular del negocio y regístralo con su número '
        '(puedes pasar el número desde tu WhatsApp personal).',
    'En tu página de Facebook: Configuración → WhatsApp (o Cuentas vinculadas). Si aparece un '
        'número personal, desconéctalo.',
    'Conecta el número de WhatsApp Business: te llegará un código de verificación.',
    'Escribe aquí el mismo número y guarda.',
    'Si un lanzamiento falló por "WhatsApp personal", vuelve a lanzar: solo se crearán los '
        'anuncios que faltan.',
  ];

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Card(
      child: ExpansionTile(
        leading: const Icon(Icons.help_outline),
        title: const Text('Cómo conectar WhatsApp Business'),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        children: [
          for (var i = 0; i < _pasos.length; i++)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  CircleAvatar(radius: 11, child: Text('${i + 1}', style: t.labelSmall)),
                  const SizedBox(width: 10),
                  Expanded(child: Text(_pasos[i], style: t.bodyMedium)),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
