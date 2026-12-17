import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_colors.dart';
import '../providers/pf_provider.dart';

// Onglet Pump.fun — étape 1 : l'enregistreur (données seulement, aucun ordre).
class PfScreen extends ConsumerStatefulWidget {
  const PfScreen({super.key});
  @override
  ConsumerState<PfScreen> createState() => _PfScreenState();
}

class _PfScreenState extends ConsumerState<PfScreen> {
  bool _busy = false;
  String? _error;

  Future<void> _toggle(bool on) async {
    setState(() { _busy = true; _error = null; });
    final err = await pfSetEnabled(on);
    if (!mounted) return;
    setState(() { _busy = false; _error = err; });
    ref.invalidate(pfStatusProvider);
  }

  @override
  Widget build(BuildContext context) {
    final st = ref.watch(pfStatusProvider);
    return Scaffold(
      backgroundColor: AppColors.background,
      body: st.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(child: Text('Error: $e', style: const TextStyle(color: AppColors.error))),
        data: (s) => s['unreachable'] != null
            ? Center(child: Padding(
                padding: const EdgeInsets.all(24),
                child: Text('Recorder unreachable: ${s['unreachable']}',
                    style: const TextStyle(color: AppColors.error))))
            : _body(s),
      ),
    );
  }

  Widget _body(Map<String, dynamic> s) {
    final enabled = s['enabled'] == true, connected = s['connected'] == true;
    final day = (s['last_24h'] as Map?) ?? {};
    final rate = (s['graduation_rate'] as Map?) ?? {};
    final ttg = (s['minutes_to_graduate_7d'] as Map?) ?? {};
    final candles = (s['candles'] as Map?) ?? {};
    final recent = ((s['recent_graduations'] as List?) ?? const []).cast<Map>();
    final birth = (s['hype'] is Map ? (s['hype'] as Map)['graduated_birth_24h'] as Map? : null) ?? {};
    final label = !enabled ? 'RECORDER STOPPED' : connected ? 'RECORDING' : 'RECONNECTING…';
    final color = !enabled ? AppColors.textSecondary : connected ? AppColors.success : AppColors.warning;

    return ListView(padding: const EdgeInsets.all(16), children: [
      _card(Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Icon(Icons.fiber_manual_record, color: color, size: 14),
          const SizedBox(width: 8),
          Text(label, style: TextStyle(color: color, fontWeight: FontWeight.bold, fontSize: 16)),
          const Spacer(),
          ElevatedButton(
            onPressed: _busy ? null : () => _toggle(!enabled),
            style: ElevatedButton.styleFrom(
              backgroundColor: enabled ? AppColors.error : AppColors.success, foregroundColor: Colors.white),
            child: Text(enabled ? 'Stop recorder' : 'Start recorder'),
          ),
        ]),
        const SizedBox(height: 10),
        const Text(
          'Step 1 of the pump.fun bot: free data only — no wallet, no orders. It saves every new token and '
          'every graduation, then the price candles before and after graduation (GeckoTerminal).',
          style: TextStyle(color: AppColors.textSecondary, fontSize: 12.5)),
        if (s['recording_since'] != null) ...[
          const SizedBox(height: 6),
          Text('Recording since ${_when(s['recording_since'])}',
              style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
        ],
        if (_error != null || s['last_error'] != null) ...[
          const SizedBox(height: 8),
          Text('⚠ ${_error ?? s['last_error']}', style: const TextStyle(color: AppColors.warning, fontSize: 12)),
        ],
      ])),
      const SizedBox(height: 12),
      _card(Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _title('📥 Last 24 hours'),
        _row('New tokens', '${day['new_tokens'] ?? 0}'),
        _row('Graduations', '${day['graduations'] ?? 0}'),
        if (((birth['graduated'] as num?) ?? 0) > 0)
          _row('Graduated coins born outside the feed', _outside(birth)),
        _row('Hours listened', '${day['hours_listened'] ?? 0} / 24'),
        if (((birth['graduated'] as num?) ?? 0) > 0)
          const Padding(
            padding: EdgeInsets.only(top: 4),
            child: Text(
              'Coins made by launch tools are not shown by the free feed when they are born, only when they '
              'graduate. Their name and X link are read from the Solana blockchain instead.',
              style: TextStyle(color: AppColors.textSecondary, fontSize: 12))),
        const Divider(color: AppColors.cardBorder),
        _row('Graduation rate (coins seen born)',
            rate['pct'] == null
                ? 'measuring… (needs tokens older than 24 h)'
                : '${rate['pct']}%  (${rate['graduated']} of ${rate['tokens_older_than_24h']})'),
        _row('Median time to graduate',
            ttg['median'] == null ? '-' : '${ttg['median']} min  (${ttg['n']} seen, 7 days)'),
      ])),
      if (s['hype'] is Map) ...[
        const SizedBox(height: 12),
        _hypeCard((s['hype'] as Map).cast<String, dynamic>()),
      ],
      const SizedBox(height: 12),
      _card(Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _title('🕯 Price candles'),
        _row('Saved', '${candles['done'] ?? 0}'),
        _row('Waiting (read ~17 h after graduation)', '${candles['waiting'] ?? 0}'),
        _row('Due now', '${candles['due_now'] ?? 0}'),
        _row('Failed', '${candles['failed'] ?? 0}'),
        _row('GeckoTerminal calls today',
            '${candles['gt_calls_today'] ?? 0}${candles['gt_paused'] == true ? '  (paused: rate limit)' : ''}'),
        if (s['db_mb'] != null) _row('Data on disk', '${s['db_mb']} MB'),
      ])),
      const SizedBox(height: 12),
      _card(Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        _title('🎓 Latest graduations'),
        if (recent.isEmpty)
          const Text('None yet', style: TextStyle(color: AppColors.textSecondary))
        else
          ...recent.map((g) => Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Row(children: [
                  Expanded(child: Text(
                    '${(g['symbol'] ?? '').toString().isEmpty ? _short(g['mint']) : g['symbol']}'
                    '${g['name'] != null ? '  ·  ${g['name']}' : ''}',
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: AppColors.textPrimary, fontSize: 13))),
                  const SizedBox(width: 8),
                  Text(
                    g['minutes_to_graduate'] != null
                        ? '${_when(g['ts'])} · in ${g['minutes_to_graduate']} min'
                        : g['born_in_feed'] == 0 || g['born_in_feed'] == false
                            ? '${_when(g['ts'])} · born outside the feed'
                            : '${_when(g['ts'])} · created before recording',
                    style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
                ]),
              )),
      ])),
      const SizedBox(height: 12),
      _card(const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('🗺 Next steps', style: TextStyle(color: AppColors.textPrimary, fontWeight: FontWeight.bold)),
        SizedBox(height: 6),
        Text(
          '2. Paper bot for graduation trading, tested on the recorded candles with fees, delay and slippage.\n'
          '3. Copy-trading on paper (needs a PumpPortal key with 0.02 SOL — you create it).\n'
          '4. Sniping on paper, with a realistic delay.\n'
          '5. Real money only if a paper strategy stays profitable after costs for weeks — your own wallet, '
          'started by you.\n'
          'Launching tokens is not part of the bot.',
          style: TextStyle(color: AppColors.textSecondary, fontSize: 12.5)),
      ])),
    ]);
  }

  // Signaux « hype » gratuits (sans accès X payant) : mots des noms, posts X copiés,
  // lien X des jetons, boosts payés DexScreener. Enregistrés pour l'étape 2, pas tradés.
  Widget _hypeCard(Map<String, dynamic> h) {
    final nar = ((h['narratives_1h'] as List?) ?? const []).cast<Map>();
    final posts = ((h['hot_posts_6h'] as List?) ?? const []).cast<Map>();
    final accounts = ((h['top_accounts_24h'] as List?) ?? const []).cast<Map>();
    final dex = (h['dexscreener_24h'] as Map?) ?? {};
    final errors = ((h['errors'] as List?) ?? const []).cast<Object>();
    const none = TextStyle(color: AppColors.textSecondary, fontSize: 12.5);
    return _card(Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      _title('📣 Hype (free signals)'),
      _sub('Hot words in new coin names — last hour'),
      if (nar.isEmpty)
        const Text('Nothing stands out right now', style: none)
      else
        ...nar.map((n) => _row(n['word'].toString(),
            '${n['tokens_1h']} coins · ${n['x_normal']}× normal · ${n['graduated_24h']} graduated (24 h)')),
      const Divider(color: AppColors.cardBorder),
      _sub('X posts copied by several coins — last 6 h'),
      if (posts.isEmpty)
        const Text('None yet', style: none)
      else
        ...posts.map((p) => _row('@${p['handle'] ?? '?'}', '${p['tokens']} coins · ${p['graduated']} graduated')),
      const Divider(color: AppColors.cardBorder),
      _sub('Accounts whose posts get copied most — last 24 h'),
      if (accounts.isEmpty)
        const Text('None yet', style: none)
      else
        ...accounts.map((a) => _row('@${a['handle']}',
            '${a['tokens']} coins from ${a['posts']} posts · ${a['graduated']} graduated')),
      const Divider(color: AppColors.cardBorder),
      _sub('X link on the coin — last 24 h'),
      _row('Graduated coins', _split(h['x_link_graduated_24h'])),
      _row('All new coins', _split(h['x_link_all_new_24h'])),
      const Divider(color: AppColors.cardBorder),
      _sub('DexScreener paid boosts — last 24 h'),
      _row('pump.fun coins boosted', '${dex['boosted'] ?? 0}  (${dex['boosted_graduated'] ?? 0} graduated)'),
      _row('Paid profiles', '${dex['profiles'] ?? 0}'),
      for (final e in errors)
        Padding(padding: const EdgeInsets.only(top: 6),
            child: Text('⚠ $e', style: const TextStyle(color: AppColors.warning, fontSize: 12))),
      const SizedBox(height: 8),
      const Text(
        'Free sources only (no paid X access): each coin\'s own X link, DexScreener boosts and coin names. '
        'Recorded, not traded — step 2 will test whether they help after costs.',
        style: TextStyle(color: AppColors.textSecondary, fontSize: 12)),
    ]));
  }

  static String _split(Object? m) {
    if (m is! Map) return '-';
    final read = (m['read'] as num?)?.toInt() ?? 0, pending = (m['pending'] as num?)?.toInt() ?? 0;
    if (read == 0) return pending > 0 ? 'reading… ($pending waiting)' : '-';
    String pct(int v) => '${(100 * v / read).round()}%';
    int n(String k) => (m[k] as num?)?.toInt() ?? 0;
    final other = n('community') + n('search') + n('other');
    final unknown = n('unknown');
    return 'post ${pct(n('tweet'))} · account ${pct(n('account'))} · other ${pct(other)} · none ${pct(n('none'))}'
        '${pending > 0 ? '  ($pending waiting)' : ''}${unknown > 0 ? '  ($unknown unreadable)' : ''}';
  }

  static String _outside(Map b) {
    final g = (b['graduated'] as num?)?.toInt() ?? 0, seen = (b['born_in_feed'] as num?)?.toInt() ?? 0;
    final out = g - seen;
    return '$out of $g (${g > 0 ? (100 * out / g).round() : 0}%) · ${b['read_from_solana'] ?? 0} read from Solana';
  }

  Widget _sub(String t) => Padding(
        padding: const EdgeInsets.only(top: 2, bottom: 4),
        child: Text(t, style: const TextStyle(color: AppColors.textSecondary, fontSize: 12, fontWeight: FontWeight.w600)));

  static String _short(Object? mint) {
    final m = (mint ?? '').toString();
    return m.length > 10 ? '${m.substring(0, 4)}…${m.substring(m.length - 4)}' : m;
  }

  static String _when(Object? ts) {
    if (ts is! num) return '-';
    final d = DateTime.fromMillisecondsSinceEpoch(ts.toInt() * 1000).toLocal();
    String two(int v) => v.toString().padLeft(2, '0');
    return '${two(d.day)}/${two(d.month)} ${two(d.hour)}:${two(d.minute)}';
  }

  Widget _card(Widget child) => Container(
        width: double.infinity,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: AppColors.cardBackground, borderRadius: BorderRadius.circular(12)),
        child: child,
      );

  Widget _title(String t) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Text(t, style: const TextStyle(color: AppColors.textPrimary, fontWeight: FontWeight.bold)));

  Widget _row(String k, String v) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 3),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(child: Text(k, style: const TextStyle(color: AppColors.textSecondary, fontSize: 13))),
          const SizedBox(width: 8),
          Flexible(child: Text(v, textAlign: TextAlign.right,
              style: const TextStyle(color: AppColors.textPrimary, fontWeight: FontWeight.w600, fontSize: 13))),
        ]));
}
