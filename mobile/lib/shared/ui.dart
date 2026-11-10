import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../core/models.dart';

/// Formato usado en Perú: "S/ 1,234.50" (el locale es_PE de intl pone el símbolo al final).
final _amount = NumberFormat('#,##0.00', 'en_US');
final _integer = NumberFormat('#,##0', 'en_US');

String money(double amount, String moneda) {
  final symbol = switch (moneda) {
    'PEN' => 'S/',
    'USD' => r'US$',
    _ => moneda,
  };
  return '$symbol ${_amount.format(amount)}';
}

String fmtDate(DateTime d) => DateFormat('dd/MM/yyyy').format(d);

String apiDate(DateTime d) => DateFormat('yyyy-MM-dd').format(d);

String fmtInt(int? n) => n == null ? '—' : _integer.format(n);

void showError(BuildContext context, Object error) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(
      SnackBar(
        content: Text(error.toString()),
        backgroundColor: Theme.of(context).colorScheme.error,
        behavior: SnackBarBehavior.floating,
      ),
    );
}

void showInfo(BuildContext context, String msg) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(msg), behavior: SnackBarBehavior.floating));
}

class EstadoChip extends StatelessWidget {
  const EstadoChip(this.estado, {super.key});

  final String estado;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final color = switch (estado) {
      'OPTIMIZADO' || 'LISTO' => scheme.tertiaryContainer,
      'LANZADO' || 'ACTIVO' => scheme.primaryContainer,
      'PAUSED' || 'PAUSADO' => scheme.secondaryContainer,
      'ERROR' || 'FAILED' || 'REJECTED' => scheme.errorContainer,
      _ => scheme.surfaceContainerHighest,
    };
    return Chip(
      label: Text(estadosPlan[estado] ?? estado),
      backgroundColor: color,
      visualDensity: VisualDensity.compact,
      side: BorderSide.none,
    );
  }
}

/// Muestra loading / error con reintento / contenido.
class ErrorRetry extends StatelessWidget {
  const ErrorRetry({required this.error, required this.onRetry, super.key});

  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(Icons.cloud_off, size: 48),
          const SizedBox(height: 12),
          Text(error.toString(), textAlign: TextAlign.center),
          const SizedBox(height: 12),
          FilledButton.tonal(onPressed: onRetry, child: const Text('Reintentar')),
        ],
      ),
    ),
  );
}
