import 'package:flutter/material.dart';

/// Barras simples (sin dependencias) que nunca desbordan: la altura de cada barra es una
/// fracción del alto disponible y las etiquetas se muestran espaciadas y escaladas para caber,
/// sin importar el ancho del celular ni el tamaño de letra.
class BarSeries extends StatelessWidget {
  const BarSeries({
    required this.values,
    required this.labels,
    this.tooltips,
    this.height = 120,
    super.key,
  });

  final List<num> values;
  final List<String> labels;
  final List<String>? tooltips;
  final double height;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final maxV = values.fold<num>(0, (m, v) => v > m ? v : m);
    return LayoutBuilder(
      builder: (context, c) {
        // Una etiqueta cada `paso` barras, para que entren con letra grande.
        final porBarra = c.maxWidth / (values.isEmpty ? 1 : values.length);
        final paso = (28 / porBarra).ceil().clamp(1, 1 << 20);
        return SizedBox(
          height: height,
          child: Column(
            children: [
              Expanded(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (var i = 0; i < values.length; i++)
                      Expanded(
                        child: Tooltip(
                          message: tooltips?[i] ?? '${labels[i]}: ${values[i]}',
                          child: Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 1.5),
                            child: Align(
                              alignment: Alignment.bottomCenter,
                              child: FractionallySizedBox(
                                heightFactor: maxV <= 0
                                    ? 0.03
                                    : (0.03 + 0.97 * values[i] / maxV).clamp(0.03, 1.0),
                                widthFactor: 1,
                                child: DecoratedBox(
                                  decoration: BoxDecoration(
                                    color: scheme.primary,
                                    borderRadius: const BorderRadius.vertical(
                                      top: Radius.circular(3),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
              ),
              const SizedBox(height: 4),
              SizedBox(
                height: 16,
                child: Row(
                  children: [
                    for (var i = 0; i < labels.length; i++)
                      Expanded(
                        child: i % paso == 0
                            ? FittedBox(
                                fit: BoxFit.scaleDown,
                                child: Text(
                                  labels[i],
                                  style: Theme.of(context).textTheme.labelSmall,
                                  maxLines: 1,
                                ),
                              )
                            : const SizedBox.shrink(),
                      ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// Tarjetas de estadísticas en dos columnas con altura natural (sin proporciones fijas).
class StatWrap extends StatelessWidget {
  const StatWrap({required this.children, this.spacing = 8, super.key});

  final List<Widget> children;
  final double spacing;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final columnas = c.maxWidth < 280 ? 1 : 2;
      final ancho = (c.maxWidth - spacing * (columnas - 1)) / columnas;
      return Wrap(
        spacing: spacing,
        runSpacing: spacing,
        children: [for (final w in children) SizedBox(width: ancho, child: w)],
      );
    },
  );
}
