import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Contactos que dejaron los clientes en la landing del plan (con el anuncio que los trajo).
class LeadsCard extends ConsumerWidget {
  const LeadsCard({required this.plan, super.key});

  final Plan plan;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final async = ref.watch(leadsProvider(plan.id));
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.contact_phone_outlined),
                const SizedBox(width: 8),
                Expanded(child: Text('Contactos de la landing', style: t.titleMedium)),
                if (async.value != null) Text('${async.value!.length}', style: t.titleMedium),
              ],
            ),
            const SizedBox(height: 8),
            async.when(
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text('No se pudo cargar: $e', style: t.bodySmall),
              data: (list) => list.isEmpty
                  ? Text(
                      'Aún no hay contactos. Aparecerán aquí cuando alguien llene el '
                      'formulario de tu landing.',
                      style: t.bodyMedium,
                    )
                  : Column(
                      children: [
                        for (final l in list)
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            leading: const CircleAvatar(child: Icon(Icons.person_outline)),
                            title: Text(l.nombre),
                            subtitle: Text(
                              [
                                l.telefono,
                                l.anuncio != null
                                    ? 'vino de ${canales[l.anuncio!.split('-').first] ?? l.anuncio}'
                                    : 'visita directa',
                                DateFormat('dd/MM HH:mm').format(l.creado),
                                if (l.mensaje != null) '«${l.mensaje}»',
                              ].join(' · '),
                            ),
                            trailing: IconButton(
                              tooltip: 'Copiar número',
                              icon: const Icon(Icons.copy),
                              onPressed: () {
                                Clipboard.setData(ClipboardData(text: l.telefono));
                                showInfo(context, 'Número copiado');
                              },
                            ),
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
