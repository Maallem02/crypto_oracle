import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/dio_client.dart';

// ── Pump.fun — étape 1 : l'enregistreur (2026-11-17) ──────────────────────────
// Données gratuites seulement : chaque nouveau jeton et chaque graduation
// (PumpPortal), puis les bougies GeckoTerminal. Aucun portefeuille, aucun ordre.
// Endpoints : /trading/pf/status|start|stop.

/// Statut de l'enregistreur, relu toutes les 20 s tant que l'onglet est ouvert.
final pfStatusProvider = StreamProvider.autoDispose<Map<String, dynamic>>((ref) async* {
  final dio = DioClient.create();
  while (true) {
    try {
      final r = await dio.get('/trading/pf/status');
      yield (r.data as Map).cast<String, dynamic>();
    } on DioException catch (e) {
      yield {'unreachable': e.message ?? e.toString()};
    }
    await Future.delayed(const Duration(seconds: 20));
  }
});

/// Marche / arrêt de l'enregistreur. Retourne un message d'erreur, ou null.
Future<String?> pfSetEnabled(bool on) async {
  try {
    await DioClient.create().post(on ? '/trading/pf/start' : '/trading/pf/stop');
    return null;
  } on DioException catch (e) {
    final data = e.response?.data;
    return (data is Map && data['detail'] != null) ? data['detail'].toString() : (e.message ?? e.toString());
  }
}
