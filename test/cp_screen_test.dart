// Draws the Co-pilot tab with the REAL /trading/cp/status answer of 01/11/2026
// (test/fixtures/cp_status.json) plus two pending alerts built from real BTC
// M15 bars — one too big for the minimum lot, one sized — and an alert list
// covering every state. Phone and desktop sizes. Any exception or layout
// overflow fails the test.
import 'dart:convert';
import 'dart:io';

import 'package:crypto_oracle/features/bot/providers/cp_provider.dart';
import 'package:crypto_oracle/features/bot/screens/cp_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> _load(String name) =>
    (jsonDecode(File('test/fixtures/$name').readAsStringSync()) as Map).cast<String, dynamic>();

class _FakeCp extends CpNotifier {
  _FakeCp(Map<String, dynamic> status, {Map<String, dynamic> telegram = const {}}) {
    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final info = <String, Map<String, dynamic>>{};
    (status['symbols'] as Map).forEach((k, v) => info[k as String] = (v as Map).cast<String, dynamic>());
    state = CpState(
      loaded: true,
      enabled: true,
      lastScanAgeMin: 0.4,
      symbolInfo: info,
      pending: [
        for (final p in (status['pending'] as List))
          (p as Map).cast<String, dynamic>()..['expires_ts'] = now + 1500,
      ],
      stats: (status['stats'] as Map).cast<String, dynamic>(),
      reasons: (status['reasons'] as List).cast<String>(),
      telegram: telegram,
      updatedAt: DateTime.now(),
    );
  }

  @override
  Future<void> refresh() async {}
}

Future<void> _pump(WidgetTester tester, Size size, {Map<String, dynamic> telegram = const {}, bool lvn = false}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  var status = _load('cp_status.json');
  var alerts = _load('cp_alerts.json')['alerts'] as List;
  if (lvn) {
    status = _withLvn(status);
    alerts = [..._lvnHistory(alerts), ...alerts];
  }
  await tester.pumpWidget(ProviderScope(
    overrides: [
      cpProvider.overrideWith((ref) => _FakeCp(status, telegram: telegram)),
      cpAlertsProvider.overrideWith((ref) => Stream.value(alerts)),
    ],
    child: const MaterialApp(home: CpScreen()),
  ));
  await tester.pump(const Duration(milliseconds: 100));
}

// HVN / LVN (14/12) : le statut réel + une alerte LVN construite depuis l'alerte BTC réelle (sans profil de
// session, comme une alerte LVN qui arriverait sans lui), les nœuds du jour et le score par famille.
Map<String, dynamic> _withLvn(Map<String, dynamic> status) {
  final s = (jsonDecode(jsonEncode(status)) as Map).cast<String, dynamic>();
  final pending = s['pending'] as List;
  final btc = (pending.firstWhere((p) => p['symbol'] == 'BTC') as Map).cast<String, dynamic>();
  final e = (btc['entry'] as num).toDouble();
  final nodes = {'day': 20000, 'hvn': [e - 300, e + 600], 'lvn': [e + 20], 'from_day': 19995, 'to_day': 19999};
  pending.add(Map<String, dynamic>.from(btc)
    ..['id'] = 99
    ..['setup'] = 'lvn'
    ..['lvn'] = e + 20
    ..['kind'] = 'rejection'
    ..['target'] = e - 300
    ..['poc'] = null
    ..['vah'] = null
    ..['val'] = null
    ..['nodes'] = nodes
    ..['snapshot'] = {'m15': (btc['snapshot'] as Map)['m15']});
  ((s['symbols'] as Map)['BTC'] as Map)['nodes'] = {
    ...nodes, 'hvn_above': e + 600, 'hvn_below': e - 300, 'lvn_above': e + 20, 'lvn_below': null};
  (s['stats'] as Map)['by_setup'] = {
    'vahval': {'n': 5, 'resolved': 4, 'avg_r': 0.4, 'sum_r': 1.6, 'win_pct': 50.0},
    'lvn': {'n': 1, 'resolved': 0, 'avg_r': null, 'sum_r': null, 'win_pct': null}};
  return s;
}

List _lvnHistory(List alerts) => [
  Map<String, dynamic>.from((alerts.first as Map).cast<String, dynamic>())
    ..['id'] = 98
    ..['setup'] = 'lvn'
    ..['lvn'] = 77000.0
    ..['decision'] = 'skip'
    ..['mech_r'] = 2.4
    ..['mech_why'] = 'target',
];

void main() {
  for (final size in const [Size(375, 812), Size(1280, 900)]) {
    testWidgets('co-pilot tab draws at ${size.width.toInt()} px', (tester) async {
      await _pump(tester, size);
      expect(tester.takeException(), isNull);
      expect(find.text('🔴 SELL at VAH — BTC'), findsOneWidget);
      expect(find.text('🟢 BUY at VAL — GOLD'), findsOneWidget);
      expect(find.widgetWithText(ElevatedButton, 'TAKE'), findsNWidgets(2));
      expect(find.widgetWithText(OutlinedButton, 'SKIP'), findsNWidgets(2));
      expect(find.textContaining('Even the smallest lot'), findsOneWidget);   // BTC: min lot above 1%
      expect(find.textContaining('lot 0.02'), findsOneWidget);                // gold: sized
      expect(find.textContaining('left'), findsWidgets);
      await tester.scrollUntilVisible(find.text('📲 Telegram notifications'), 400,
        scrollable: find.byType(Scrollable).first);
      expect(find.textContaining('@BotFather'), findsOneWidget);             // pas encore de jeton : les étapes
      expect(tester.widget<ElevatedButton>(find.widgetWithText(ElevatedButton, 'Link my phone')).onPressed, isNull);
      await tester.scrollUntilVisible(find.text('📜 Alerts and your answers'), 400,
        scrollable: find.byType(Scrollable).first);
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Add result'), findsOneWidget);
      expect(find.text('Edit result'), findsOneWidget);
      expect(find.textContaining('CPI in 10 min'), findsOneWidget);
      expect(find.text('test: hidden until you answer'), findsOneWidget);     // #2 attend : résultat (stop) caché
      expect(find.text('test: -1.00R (stop)'), findsOneWidget);               // #5 répondue : affiché, #2 non
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());                              // stops the 1 s ticker
    });
  }

  for (final size in const [Size(375, 812), Size(1280, 900)]) {
    testWidgets('telegram linked, with an error, at ${size.width.toInt()} px', (tester) async {
      await _pump(tester, size, telegram: const {
        'configured': true, 'linked': true, 'name': 'Sam', 'bot': 'crypto_oracle_alerts_bot',
        'last_sent': '2026-11-02T10:01:02+00:00',
        'last_error': '10:05 UTC Telegram error 403: Forbidden: bot was blocked by the user',
      });
      await tester.scrollUntilVisible(find.text('📲 Telegram notifications'), 400,
        scrollable: find.byType(Scrollable).first);
      await tester.pump(const Duration(milliseconds: 100));
      expect(tester.takeException(), isNull);
      expect(find.textContaining('Linked to Sam via @crypto_oracle_alerts_bot'), findsOneWidget);
      expect(find.textContaining('bot was blocked'), findsOneWidget);
      expect(find.widgetWithText(OutlinedButton, 'Send test'), findsOneWidget);
      expect(find.widgetWithText(ElevatedButton, 'Re-link'), findsOneWidget);
      expect(find.textContaining('Telegram pings your phone'), findsNothing);   // alertes en attente : pas de carte « No setup »
      await tester.pumpWidget(const SizedBox());
    });
  }

  for (final size in const [Size(375, 812), Size(1280, 900)]) {
    testWidgets('LVN alert, HVN / LVN levels and score draw at ${size.width.toInt()} px', (tester) async {
      await _pump(tester, size, lvn: true);
      expect(tester.takeException(), isNull);
      expect(find.text('🔴 SELL at LVN — BTC'), findsOneWidget);
      expect(find.text('🔴 SELL at VAH — BTC'), findsOneWidget);            // l'alerte VAH / VAL reste
      expect(find.text('Target HVN'), findsOneWidget);
      expect(find.text('Target POC'), findsNWidgets(2));
      expect(find.textContaining('5-day profile: HVN'), findsOneWidget);
      expect(find.widgetWithText(ElevatedButton, 'TAKE'), findsNWidgets(3));
      await tester.scrollUntilVisible(find.text('📊 Levels now'), 400, scrollable: find.byType(Scrollable).first);
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.textContaining('nearest: LVN above'), findsOneWidget);    // BTC seulement (l'or n'a pas de nœuds ici)
      await tester.scrollUntilVisible(find.textContaining('LVN rule'), 400, scrollable: find.byType(Scrollable).first);
      expect(find.textContaining('VAH / VAL rule'), findsOneWidget);
      await tester.scrollUntilVisible(find.textContaining('SELL LVN').first, 400, scrollable: find.byType(Scrollable).first);
      await tester.pump(const Duration(milliseconds: 100));
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    });
  }

  testWidgets('a reason chip toggles', (tester) async {
    await _pump(tester, const Size(375, 812));
    final chip = find.widgetWithText(FilterChip, 'weak candle').first;
    await tester.tap(chip);
    await tester.pump();
    expect(tester.widget<FilterChip>(chip).selected, isTrue);
    await tester.pumpWidget(const SizedBox());
  });
}
