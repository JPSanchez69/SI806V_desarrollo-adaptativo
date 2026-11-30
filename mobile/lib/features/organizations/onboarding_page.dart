import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/providers.dart';
import '../../shared/ui.dart';

/// Primera vez: el usuario registra su negocio (empresa o emprendimiento).
class OnboardingPage extends ConsumerStatefulWidget {
  const OnboardingPage({super.key});

  @override
  ConsumerState<OnboardingPage> createState() => _OnboardingPageState();
}

class _OnboardingPageState extends ConsumerState<OnboardingPage> {
  final _form = GlobalKey<FormState>();
  final _nombre = TextEditingController();
  final _whatsapp = TextEditingController();
  String _industria = 'generica';
  bool _saving = false;

  @override
  void dispose() {
    _nombre.dispose();
    _whatsapp.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    setState(() => _saving = true);
    try {
      final org = await ref.read(apiProvider).createOrganization({
        'nombre': _nombre.text.trim(),
        'industria': _industria,
        if (_whatsapp.text.trim().isNotEmpty) 'whatsapp': _whatsapp.text.trim(),
      });
      ref.read(selectedOrgProvider.notifier).select(org.id);
      ref.invalidate(meProvider);
      if (mounted) context.go('/');
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final industries = ref.watch(industriesProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Tu negocio')),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const Text('Cuéntanos sobre tu negocio para adaptar las propuestas a tu rubro.'),
            const SizedBox(height: 20),
            TextFormField(
              controller: _nombre,
              decoration: const InputDecoration(
                labelText: 'Nombre del negocio',
                border: OutlineInputBorder(),
              ),
              validator: (v) => (v == null || v.trim().isEmpty) ? 'Obligatorio' : null,
            ),
            const SizedBox(height: 12),
            industries.when(
              data: (list) => DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: _industria,
                decoration: const InputDecoration(labelText: 'Rubro', border: OutlineInputBorder()),
                items: [
                  for (final i in list)
                    DropdownMenuItem(
                      value: i.code,
                      child: Text(i.nombre, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: (v) => setState(() => _industria = v ?? 'generica'),
              ),
              loading: () => const LinearProgressIndicator(),
              error: (e, _) => Text('No se pudieron cargar los rubros: $e'),
            ),
            const SizedBox(height: 12),
            TextFormField(
              controller: _whatsapp,
              keyboardType: TextInputType.phone,
              decoration: const InputDecoration(
                labelText: 'WhatsApp (opcional)',
                hintText: '+51987654321',
                border: OutlineInputBorder(),
              ),
              validator: (v) {
                if (v == null || v.trim().isEmpty) return null;
                return RegExp(r'^\+?[0-9]{8,15}$').hasMatch(v.trim()) ? null : 'Número inválido';
              },
            ),
            const SizedBox(height: 24),
            FilledButton(
              onPressed: _saving ? null : _save,
              child: Text(_saving ? 'Guardando…' : 'Continuar'),
            ),
          ],
        ),
      ),
    );
  }
}
