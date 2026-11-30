import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Crear (planId == null) o editar un plan. Valida igual que la API (400 local).
class PlanFormPage extends ConsumerStatefulWidget {
  const PlanFormPage({this.planId, this.initialObjetivo, super.key});

  final String? planId;

  /// Objetivo sugerido por el diagnóstico del agente (plan nuevo).
  final String? initialObjetivo;

  @override
  ConsumerState<PlanFormPage> createState() => _PlanFormPageState();
}

class _PlanFormPageState extends ConsumerState<PlanFormPage> {
  final _form = GlobalKey<FormState>();
  final _nombre = TextEditingController();
  final _presupuesto = TextEditingController();
  final _descripcion = TextEditingController();
  late String _objetivo = widget.initialObjetivo ?? 'LEADS';
  DateTime? _inicio;
  DateTime? _fin;
  bool _saving = false;
  bool _loaded = false;

  bool get _editing => widget.planId != null;

  @override
  void dispose() {
    _nombre.dispose();
    _presupuesto.dispose();
    _descripcion.dispose();
    super.dispose();
  }

  void _fill(Plan p) {
    if (_loaded) return;
    _loaded = true;
    _nombre.text = p.nombre;
    _presupuesto.text = p.presupuestoTotal.toStringAsFixed(2);
    _descripcion.text = p.descripcion ?? '';
    _objetivo = p.objetivo;
    _inicio = p.fechaInicio;
    _fin = p.fechaFin;
  }

  Future<void> _pickDate({required bool inicio}) async {
    final now = DateTime.now();
    final initial = (inicio ? _inicio : _fin) ?? _inicio ?? now;
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(now.year - 1),
      lastDate: DateTime(now.year + 2),
    );
    if (picked != null) setState(() => inicio ? _inicio = picked : _fin = picked);
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    if (_inicio == null || _fin == null) {
      showError(context, 'Elige las fechas de inicio y fin');
      return;
    }
    if (_fin!.isBefore(_inicio!)) {
      showError(context, 'La fecha de fin no puede ser anterior a la de inicio');
      return;
    }
    setState(() => _saving = true);
    final body = {
      'nombre': _nombre.text.trim(),
      'objetivo': _objetivo,
      'presupuesto_total': double.parse(_presupuesto.text.replaceAll(',', '.')),
      'fecha_inicio': apiDate(_inicio!),
      'fecha_fin': apiDate(_fin!),
      if (_descripcion.text.trim().isNotEmpty) 'descripcion_negocio': _descripcion.text.trim(),
    };
    try {
      final api = ref.read(apiProvider);
      final plan = _editing
          ? await api.updatePlan(widget.planId!, body)
          : await api.createPlan(body);
      ref.invalidate(plansProvider);
      ref.invalidate(planProvider(plan.id));
      if (!mounted) return;
      if (_editing) {
        context.pop();
      } else {
        context.pushReplacement('/planes/${plan.id}');
      }
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_editing) {
      final plan = ref.watch(planProvider(widget.planId!));
      if (plan.hasValue) _fill(plan.requireValue);
      if (!plan.hasValue) {
        return Scaffold(
          appBar: AppBar(title: const Text('Editar plan')),
          body: plan.hasError
              ? ErrorRetry(
                  error: plan.error!,
                  onRetry: () => ref.invalidate(planProvider(widget.planId!)),
                )
              : const Center(child: CircularProgressIndicator()),
        );
      }
    }
    final moneda = ref.watch(currentOrgProvider)?.moneda ?? 'PEN';

    return Scaffold(
      appBar: AppBar(title: Text(_editing ? 'Editar plan' : 'Nuevo plan')),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            TextFormField(
              controller: _nombre,
              decoration: const InputDecoration(
                labelText: 'Nombre de la campaña',
                border: OutlineInputBorder(),
              ),
              validator: (v) => (v == null || v.trim().isEmpty) ? 'Obligatorio' : null,
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              isExpanded: true,
              initialValue: _objetivo,
              decoration: const InputDecoration(
                labelText: 'Objetivo',
                border: OutlineInputBorder(),
              ),
              items: [
                for (final e in objetivos.entries)
                  DropdownMenuItem(
                    value: e.key,
                    child: Text(e.value, overflow: TextOverflow.ellipsis),
                  ),
              ],
              onChanged: (v) => setState(() => _objetivo = v ?? _objetivo),
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: _presupuesto,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
              decoration: InputDecoration(
                labelText: 'Presupuesto total ($moneda)',
                border: const OutlineInputBorder(),
              ),
              validator: (v) {
                final n = double.tryParse((v ?? '').replaceAll(',', '.'));
                if (n == null) return 'Ingresa un monto';
                if (n <= 0) return 'Debe ser mayor a 0';
                return null;
              },
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () => _pickDate(inicio: true),
                    icon: const Icon(Icons.event),
                    label: Text(_inicio == null ? 'Inicio' : fmtDate(_inicio!)),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () => _pickDate(inicio: false),
                    icon: const Icon(Icons.event_available),
                    label: Text(_fin == null ? 'Fin' : fmtDate(_fin!)),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: _descripcion,
              maxLines: 3,
              decoration: const InputDecoration(
                labelText: 'Describe tu negocio (opcional)',
                hintText: 'Ej.: pollería familiar con delivery en Los Olivos',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 24),
            FilledButton(
              onPressed: _saving ? null : _save,
              child: Text(_saving ? 'Guardando…' : (_editing ? 'Guardar cambios' : 'Crear plan')),
            ),
          ],
        ),
      ),
    );
  }
}
