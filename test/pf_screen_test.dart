import 'package:crypto_oracle/features/bot/providers/pf_provider.dart';
import 'package:crypto_oracle/features/bot/screens/pf_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

// Onglet Pump.fun (étape 1, enregistreur) avec des données au format de /trading/pf/status.
Map<String, dynamic> _status({bool enabled = true, bool connected = true, bool firstDay = false}) => {
  'bot': 'pumpfun_recorder', 'enabled': enabled, 'connected': connected, 'connected_since': 1794888000,
  'last_msg_age_s': 4, 'reconnects': 0, 'last_error': null, 'recording_since': 1794888000,
  'last_24h': {'new_tokens': 8123, 'graduations': 412, 'hours_listened': 23.9},
  'graduation_rate': firstDay
      ? {'tokens_older_than_24h': 0, 'graduated': 0, 'pct': null}
      : {'tokens_older_than_24h': 8000, 'graduated': 96, 'pct': 1.2},
  'minutes_to_graduate_7d': {'n': 96, 'median': 14.5},
  'recent_graduations': [
    {'mint': '5JgbHYyHGpMiwvtXxnXWCot4g1JnSHoxtBaqGpPppump', 'ts': 1794890000, 'name': 'Goon Nation',
     'symbol': 'GOON', 'created': 1794889100, 'minutes_to_graduate': 15.0},
    {'mint': 'mqw8JiZRFYjKYq4qc2ZDETPqJGLsFM8AVpjAvGjpump', 'ts': 1794889000, 'name': null, 'symbol': null,
     'created': null, 'minutes_to_graduate': null},
  ],
  'candles': {'done': 37, 'failed': 1, 'due_now': 2, 'waiting': 800, 'gt_calls_today': 120, 'gt_paused': false},
  'db_mb': 12.5,
};

Widget _wrap(Map<String, dynamic> status) => ProviderScope(
  overrides: [pfStatusProvider.overrideWith((ref) => Stream.value(status))],
  child: const MaterialApp(home: PfScreen()),
);

void main() {
  testWidgets('recording: counts, graduation rate, candles and latest graduations', (tester) async {
    await tester.pumpWidget(_wrap(_status()));
    await tester.pumpAndSettle();
    expect(find.text('RECORDING'), findsOneWidget);
    expect(find.text('Stop recorder'), findsOneWidget);
    expect(find.textContaining('no wallet, no orders'), findsOneWidget);
    expect(find.text('8123'), findsOneWidget);
    expect(find.text('412'), findsOneWidget);
    expect(find.text('1.2%  (96 of 8000)'), findsOneWidget);
    expect(find.text('14.5 min  (96 seen, 7 days)'), findsOneWidget);
    expect(find.text('800'), findsOneWidget);
    await tester.scrollUntilVisible(find.textContaining('GOON'), 300, scrollable: find.byType(Scrollable).first);
    expect(find.textContaining('GOON  ·  Goon Nation'), findsOneWidget);
    expect(find.textContaining('in 15.0 min'), findsOneWidget);
    expect(find.text('mqw8…pump'), findsOneWidget);                       // pas de nom : début…fin du mint
    expect(find.textContaining('created before recording'), findsOneWidget);
    await tester.scrollUntilVisible(find.textContaining('Launching tokens is not part'), 300,
        scrollable: find.byType(Scrollable).first);
  });

  testWidgets('hype card: words, copied X posts, X links, DexScreener boosts', (tester) async {
    final st = _status()
      ..['hype'] = {
        'narratives_1h': [
          {'word': 'gta6', 'tokens_1h': 30, 'tokens_24h': 35, 'x_normal': 20.6, 'graduated_24h': 1},
        ],
        'hot_posts_6h': [
          {'handle': 'elonmusk', 'post_id': '777', 'tokens': 12, 'first_ts': 1794889000, 'graduated': 1},
        ],
        'top_accounts_24h': [
          {'handle': 'elonmusk', 'tokens': 13, 'posts': 2, 'graduated': 1},
        ],
        'x_link_graduated_24h': {'read': 4, 'pending': 1, 'tweet': 1, 'account': 2, 'community': 0, 'search': 0,
                                 'other': 0, 'none': 1},
        'x_link_all_new_24h': {'read': 0, 'pending': 36, 'tweet': 0, 'account': 0, 'community': 0, 'search': 0,
                               'other': 0, 'none': 0},
        'dexscreener_24h': {'boosted': 5, 'boosted_graduated': 2, 'profiles': 9, 'latest_boosts': []},
        'errors': ['DexScreener: rate limit'],
      };
    await tester.pumpWidget(_wrap(st));
    await tester.pumpAndSettle();
    final list = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(find.text('gta6'), 200, scrollable: list);
    expect(find.text('30 coins · 20.6× normal · 1 graduated (24 h)'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('12 coins · 1 graduated'), 200, scrollable: list);
    expect(find.text('@elonmusk'), findsNWidgets(2));
    expect(find.text('13 coins from 2 posts · 1 graduated'), findsOneWidget);
    await tester.scrollUntilVisible(find.textContaining('post 25%'), 200, scrollable: list);
    expect(find.text('post 25% · account 50% · other 0% · none 25%  (1 waiting)'), findsOneWidget);
    expect(find.text('reading… (36 waiting)'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('5  (2 graduated)'), 200, scrollable: list);
    expect(find.text('⚠ DexScreener: rate limit'), findsOneWidget);
  });

  testWidgets('graduates born outside the feed: share, Solana lookups, labels', (tester) async {
    final st = _status()
      ..['recent_graduations'] = [
        {'mint': 'CQsJdr2RHiRVkW1WTZMMtpraDNHQeqcN7W748xH5pump', 'ts': 1794890000, 'name': 'The Dummymander',
         'symbol': 'Dummymander', 'created': null, 'minutes_to_graduate': null, 'born_in_feed': 0},
      ]
      ..['hype'] = {
        'narratives_1h': [], 'hot_posts_6h': [], 'top_accounts_24h': [],
        'x_link_graduated_24h': {'read': 4, 'pending': 0, 'unknown': 2, 'tweet': 2, 'account': 1, 'community': 0,
                                 'search': 0, 'other': 0, 'none': 1},
        'x_link_all_new_24h': {'read': 0, 'pending': 0},
        'graduated_birth_24h': {'graduated': 825, 'born_in_feed': 173, 'read_from_solana': 640},
        'dexscreener_24h': {'boosted': 0, 'boosted_graduated': 0, 'profiles': 0, 'latest_boosts': []},
        'errors': [],
      };
    await tester.pumpWidget(_wrap(st));
    await tester.pumpAndSettle();
    expect(find.text('652 of 825 (79%) · 640 read from Solana'), findsOneWidget);
    expect(find.textContaining('read from the Solana blockchain'), findsOneWidget);
    expect(find.text('Graduation rate (coins seen born)'), findsOneWidget);
    final list = find.byType(Scrollable).first;
    await tester.scrollUntilVisible(find.textContaining('post 50%'), 200, scrollable: list);
    expect(find.text('post 50% · account 25% · other 0% · none 25%  (2 unreadable)'), findsOneWidget);
    await tester.scrollUntilVisible(find.textContaining('Dummymander'), 200, scrollable: list);
    expect(find.textContaining('born outside the feed'), findsOneWidget);
  });

  testWidgets('first day: graduation rate still measuring', (tester) async {
    await tester.pumpWidget(_wrap(_status(firstDay: true)));
    await tester.pumpAndSettle();
    expect(find.textContaining('measuring…'), findsOneWidget);
  });

  testWidgets('stopped state', (tester) async {
    await tester.pumpWidget(_wrap(_status(enabled: false, connected: false)));
    await tester.pumpAndSettle();
    expect(find.text('RECORDER STOPPED'), findsOneWidget);
    expect(find.text('Start recorder'), findsOneWidget);
  });

  testWidgets('reconnecting state', (tester) async {
    await tester.pumpWidget(_wrap(_status(connected: false)));
    await tester.pumpAndSettle();
    expect(find.text('RECONNECTING…'), findsOneWidget);
  });

  testWidgets('backend unreachable', (tester) async {
    await tester.pumpWidget(_wrap({'unreachable': 'Connection refused'}));
    await tester.pumpAndSettle();
    expect(find.textContaining('Recorder unreachable: Connection refused'), findsOneWidget);
  });
}
