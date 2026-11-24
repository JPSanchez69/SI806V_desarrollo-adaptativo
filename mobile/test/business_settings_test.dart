import 'package:adaptads/core/models.dart';
import 'package:adaptads/features/organizations/business_settings_page.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('normaliza el WhatsApp a formato internacional', () {
    expect(normalizarWhatsapp('987 654 321'), '51987654321');
    expect(normalizarWhatsapp('+51 987654321'), '51987654321');
    expect(normalizarWhatsapp('123'), isNull);
    expect(normalizarWhatsapp(''), isNull);
  });

  test('organización con WhatsApp y permisos', () {
    final o = Organization.fromJson({
      'id': 'o1',
      'nombre': 'Pollería',
      'industria': 'restaurante',
      'moneda': 'PEN',
      'zona_horaria': 'America/Lima',
      'whatsapp': '51987654321',
      'rol': 'VIEWER',
    });
    expect(o.whatsapp, '51987654321');
    expect(o.puedeEditar, isFalse);
  });
}
