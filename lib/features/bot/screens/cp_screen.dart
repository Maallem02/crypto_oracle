import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/constants/app_colors.dart';
import '../providers/cp_provider.dart';

// ── Onglet Co-pilot (Volume Profile) ──────────────────────────────────────────
// Alertes VAH / VAL sur BTC et l'or, réponse Take / Skip de l'utilisateur. Le
// co-pilote ne passe aucun ordre : l'utilisateur trade lui-même s'il le veut.

String _price(num? v) => v == null ? '--' : v.toStringAsFixed(v >= 10000 ? 0 : 2);
String _r(num? v) => v == null ? '--' : '${v >= 0 ? '+' : ''}${v.toStringAsFixed(2)}R';
String _pct(double v) => '${v.toStringAsFixed(v == v.roundToDouble() ? 0 : 2)}%';
String _money(num v) => '${v >= 0 ? '+' : '-'}\$${v.abs().toStringAsFixed(2)}';

// HVN / LVN (14/12) : nœuds du profil de 5 jours, et alertes « LVN » (setup 'lvn').
const _hvnColor = Color(0xFFB388FF);   // violet
const _lvnColor = Color(0xFFFF9E40);   // orange
bool _isLvn(Map a) => a['setup'] == 'lvn';
String _sideText(Map a) {
  final buy = a['side'] == 'buy';
  return _isLvn(a) ? (buy ? 'BUY at LVN' : 'SELL at LVN') : (buy ? 'BUY at VAL' : 'SELL at VAH');
}
List<num> _nodeList(Map? nb, String k) => ((nb?[k] as List?) ?? const []).whereType<num>().toList();
String _nearText(Map nb) {
  String p(String k) => _price(nb[k] as num?);
  return 'nearest: LVN above ${p('lvn_above')} / below ${p('lvn_below')}  ·  HVN above ${p('hvn_above')} / below ${p('hvn_below')}';
}
String _nodesText(Map? nb) {
  final h = _nodeList(nb, 'hvn'), l = _nodeList(nb, 'lvn');
  return 'HVN ${h.isEmpty ? 'none' : h.map(_price).join(' · ')}   ·   LVN ${l.isEmpty ? 'none' : l.map(_price).join(' · ')}';
}

String _localTime(int? epoch) {
  if (epoch == null) return '--';
  final t = DateTime.fromMillisecondsSinceEpoch(epoch * 1000).toLocal();
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(t.day)}/${two(t.month)} ${two(t.hour)}:${two(t.minute)}';
}

String _updatedLabel(DateTime? t) {
  if (t == null) return 'auto-refresh 30 s';
  String two(int n) => n.toString().padLeft(2, '0');
  return 'updated ${two(t.hour)}:${two(t.minute)}:${two(t.second)} · auto 30 s';
}

class CpScreen extends ConsumerStatefulWidget {
  const CpScreen({super.key});
  @override
  ConsumerState<CpScreen> createState() => _CpScreenState();
}

class _CpScreenState extends ConsumerState<CpScreen> {
  Timer? _tick;     // compte à rebours des alertes, à la seconde

  @override
  void initState() {
    super.initState();
    Future.microtask(() => ref.read(cpProvider.notifier).refresh());
    _tick = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && ref.read(cpProvider).pending.isNotEmpty) setState(() {});
    });
  }

  @override
  void dispose() { _tick?.cancel(); super.dispose(); }

  @override
  Widget build(BuildContext context) {
    final s   = ref.watch(cpProvider);
    final ntf = ref.read(cpProvider.notifier);

    return Scaffold(
      backgroundColor: AppColors.background,
      body: RefreshIndicator(
        color: AppColors.primary,
        onRefresh: ntf.refresh,
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          physics: const AlwaysScrollableScrollPhysics(),
          child: Column(children: [
            Row(children: [
              const Expanded(child: Text('🎯 VP Co-pilot', style: TextStyle(
                color: AppColors.primary, fontWeight: FontWeight.bold, fontSize: 16))),
              Flexible(child: Text(_updatedLabel(s.updatedAt), textAlign: TextAlign.right,
                style: const TextStyle(color: AppColors.textHint, fontSize: 10))),
              IconButton(
                icon: const Icon(Icons.refresh, color: AppColors.textSecondary, size: 20),
                onPressed: ntf.refresh,
              ),
            ]),
            const SizedBox(height: 8),
            if (s.error != null) ...[
              _Banner(text: s.error!, color: AppColors.error),
              const SizedBox(height: 12),
            ],
            if (s.notice != null) ...[
              _Banner(text: s.notice!, color: AppColors.success),
              const SizedBox(height: 12),
            ],
            if (s.lastError != null) ...[
              _Banner(text: 'Last co-pilot error: ${s.lastError!}', color: AppColors.warning),
              const SizedBox(height: 12),
            ],
            for (final a in s.pending) ...[
              _AlertCard(key: ValueKey(a['id']), a: a, s: s, ntf: ntf,
                onDone: () => ref.invalidate(cpAlertsProvider)),
              const SizedBox(height: 12),
            ],
            if (s.loaded && s.pending.isEmpty) ...[
              _Card(
                title: '⏳ No setup waiting',
                child: Text(
                  s.enabled
                    ? 'A setup appears here — and as a banner on every screen — about a minute after a '
                      '15-min candle closes at VAH, VAL or an LVN with a confirmation. You then have 30 minutes to answer. '
                      '${s.telegram['linked'] == true
                        ? 'Telegram pings your phone at the same time, even when the app is closed.'
                        : 'Link Telegram below to be pinged on your phone when the app is closed.'}'
                    : 'Alerts are OFF. Turn them on below to start collecting your decisions.',
                  style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
              ),
              const SizedBox(height: 12),
            ],
            _StatusCard(s: s, ntf: ntf),
            const SizedBox(height: 12),
            _TelegramCard(s: s, ntf: ntf),
            const SizedBox(height: 12),
            _LevelsCard(s: s),
            const SizedBox(height: 12),
            _ProgressCard(s: s),
            const SizedBox(height: 12),
            _SettingsCard(s: s, ntf: ntf),
            const SizedBox(height: 12),
            _HistoryCard(ntf: ntf),
            const SizedBox(height: 12),
            const _RulesCard(),
            const SizedBox(height: 24),
          ]),
        ),
      ),
    );
  }
}

// ── Alerte en attente de réponse ──────────────────────────────────────────────
class _AlertCard extends StatefulWidget {
  final Map<String, dynamic> a;
  final CpState s;
  final CpNotifier ntf;
  final VoidCallback onDone;
  const _AlertCard({super.key, required this.a, required this.s, required this.ntf, required this.onDone});
  @override
  State<_AlertCard> createState() => _AlertCardState();
}

class _AlertCardState extends State<_AlertCard> {
  final _reasons = <String>{};
  final _note = TextEditingController();

  @override
  void dispose() { _note.dispose(); super.dispose(); }

  Future<void> _answer(String decision) async {
    final ok = await widget.ntf.decide(widget.a['id'] as int, decision, _reasons.toList(), _note.text);
    if (ok) widget.onDone();
  }

  @override
  Widget build(BuildContext context) {
    final a = widget.a;
    final buy = a['side'] == 'buy';
    final color = buy ? AppColors.success : AppColors.error;
    final left = math.max(0, (a['expires_ts'] as int) - DateTime.now().millisecondsSinceEpoch ~/ 1000);
    final mm = (left ~/ 60).toString(), ss = (left % 60).toString().padLeft(2, '0');
    final now = (widget.s.symbolInfo[a['symbol']] ?? const {})['price'] as num?;
    final lot = a['lot'] as num?;
    final bal = (a['balance_usd'] as num?) ?? 0;
    final minRisk = a['min_lot_risk_usd'] as num?;
    final snap = (a['snapshot'] as Map?)?.cast<String, dynamic>();
    final nb = a['nodes'] as Map?;
    final lvnAlert = _isLvn(a);

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppColors.cardBackground,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: color.withValues(alpha: 0.7), width: 2),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text('${buy ? '🟢' : '🔴'} ${_sideText(a)} — ${a['label']}',
            style: TextStyle(color: color, fontWeight: FontWeight.bold, fontSize: 16))),
          const SizedBox(width: 8),
          Text(left > 0 ? '$mm:$ss left' : 'closing…',
            style: TextStyle(color: left < 300 ? AppColors.warning : AppColors.textSecondary,
              fontWeight: FontWeight.bold, fontSize: 13)),
        ]),
        const SizedBox(height: 2),
        Text('#${a['id']} · ${lvnAlert ? 'LVN ${_price(a['lvn'] as num?)} · ' : ''}${a['kind']} candle closed '
            '${_localTime(a['bar_ts'] as int?)} · price now ${_price(now)}',
          style: const TextStyle(color: AppColors.textSecondary, fontSize: 11)),
        const SizedBox(height: 10),
        if (snap != null) SizedBox(height: 190, width: double.infinity, child: CustomPaint(painter: _ChartPainter(snap, a))),
        if (nb != null) ...[
          const SizedBox(height: 4),
          Text('5-day profile: ${_nodesText(nb)}',
            style: const TextStyle(color: AppColors.textSecondary, fontSize: 11)),
        ],
        const SizedBox(height: 10),
        Row(children: [
          _Stat(label: 'Entry (about)', value: _price(a['fill'] as num?)),
          _Stat(label: 'Stop', value: _price(a['stop'] as num?), color: AppColors.error),
          _Stat(label: lvnAlert ? 'Target HVN' : 'Target POC', value: _price(a['target'] as num?), color: AppColors.success),
          _Stat(label: 'Reward', value: '${((a['reward_r'] as num?) ?? 0).toStringAsFixed(1)}R'),
        ]),
        const SizedBox(height: 8),
        Text(
          lot != null
            ? 'Size for ${_pct((a['risk_pct'] as num).toDouble())} of \$${bal.toStringAsFixed(0)}: lot $lot '
              '(loses about \$${(a['risk_usd'] as num?)?.toStringAsFixed(2)} at the stop).'
            : 'Even the smallest lot (${a['min_lot']}) loses about \$${minRisk?.toStringAsFixed(2) ?? '--'} at the stop = '
              '${bal > 0 && minRisk != null ? (100 * minRisk / bal).toStringAsFixed(1) : '--'}% of \$${bal.toStringAsFixed(0)}, '
              'above your ${_pct((a['risk_pct'] as num).toDouble())} rule. You can still answer Take or Skip '
              'without trading — your answer is what we measure.',
          style: TextStyle(color: lot != null ? AppColors.textPrimary : AppColors.warning, fontSize: 12)),
        const SizedBox(height: 10),
        const Text('Why? (optional)', style: TextStyle(color: AppColors.textSecondary, fontSize: 11)),
        const SizedBox(height: 4),
        Wrap(spacing: 6, runSpacing: 4, children: [
          for (final r in widget.s.reasons)
            FilterChip(
              label: Text(r, style: const TextStyle(fontSize: 11)),
              selected: _reasons.contains(r),
              visualDensity: VisualDensity.compact,
              selectedColor: AppColors.primary.withValues(alpha: 0.25),
              onSelected: (on) => setState(() => on ? _reasons.add(r) : _reasons.remove(r)),
            ),
        ]),
        const SizedBox(height: 6),
        TextField(
          controller: _note,
          maxLength: 300,
          style: const TextStyle(color: AppColors.textPrimary, fontSize: 12),
          decoration: const InputDecoration(
            hintText: 'Note (optional): what you see on the chart', isDense: true,
            border: OutlineInputBorder(), counterText: ''),
        ),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(child: ElevatedButton(
            onPressed: widget.s.busy ? null : () => _answer('take'),
            style: ElevatedButton.styleFrom(backgroundColor: AppColors.success, foregroundColor: Colors.black,
              padding: const EdgeInsets.symmetric(vertical: 14)),
            child: const Text('TAKE', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
          )),
          const SizedBox(width: 12),
          Expanded(child: OutlinedButton(
            onPressed: widget.s.busy ? null : () => _answer('skip'),
            style: OutlinedButton.styleFrom(foregroundColor: AppColors.textPrimary,
              side: const BorderSide(color: AppColors.textSecondary),
              padding: const EdgeInsets.symmetric(vertical: 14)),
            child: const Text('SKIP', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
          )),
        ]),
        const SizedBox(height: 6),
        const Text('Answer as you would really trade — one answer per alert, it cannot be changed. '
            'Take = you would enter now with this stop; place the trade yourself in MT5 if you want to.',
          style: TextStyle(color: AppColors.textHint, fontSize: 10)),
      ]),
    );
  }
}

// ── Mini graphique : 12 h de M15, niveaux, entrée / stop / objectif, profil ──
class _ChartPainter extends CustomPainter {
  final Map<String, dynamic> snap;
  final Map<String, dynamic> a;
  _ChartPainter(this.snap, this.a);

  @override
  void paint(Canvas canvas, Size size) {
    final all = ((snap['m15'] as List?) ?? const []).cast<List>();
    if (all.isEmpty) return;
    final bars = all.length > 48 ? all.sublist(all.length - 48) : all;
    double n(dynamic v) => (v as num).toDouble();
    final stop = n(a['stop']), tgt = n(a['target']), fill = n(a['fill']);
    var lo = [for (final b in bars) n(b[3])].reduce(math.min);
    var hi = [for (final b in bars) n(b[2])].reduce(math.max);
    lo = [lo, stop, tgt, fill].reduce(math.min);
    hi = [hi, stop, tgt, fill].reduce(math.max);
    final pad = (hi - lo) * 0.06;
    lo -= pad; hi += pad;
    final chartW = size.width * 0.80, h = size.height;
    double y(double p) => h - (p - lo) / (hi - lo) * h;

    // profil de la session précédente, à droite
    final prof = (snap['profile'] as Map?)?.cast<String, dynamic>();
    if (prof != null) {
      final hist = ((prof['hist'] as List?) ?? const []).map((e) => n(e)).toList();
      final pLo = n(prof['lo']), step = n(prof['step']);
      final mx = hist.isEmpty ? 0.0 : hist.reduce(math.max);
      final paint = Paint()..color = AppColors.primary.withValues(alpha: 0.18);
      for (var i = 0; i < hist.length && mx > 0; i++) {
        final top = pLo + (i + 1) * step, bot = pLo + i * step;
        if (top < lo || bot > hi) continue;
        final w = (size.width - chartW - 4) * hist[i] / mx;
        canvas.drawRect(Rect.fromLTRB(size.width - w, y(math.min(top, hi)), size.width, y(math.max(bot, lo))), paint);
      }
    }

    // bougies
    final cw = chartW / bars.length;
    for (var i = 0; i < bars.length; i++) {
      final b = bars[i];
      final o = n(b[1]), hh = n(b[2]), ll = n(b[3]), c = n(b[4]);
      final col = c >= o ? AppColors.success : AppColors.error;
      final x = i * cw + cw / 2;
      final p = Paint()..color = col..strokeWidth = 1;
      canvas.drawLine(Offset(x, y(hh)), Offset(x, y(ll)), p);
      final top = y(math.max(o, c)), bot = y(math.min(o, c));
      canvas.drawRect(Rect.fromLTRB(x - cw * 0.35, top, x + cw * 0.35, math.max(bot, top + 1)), p);
    }

    // niveaux
    void level(double p, Color col, String label, {bool dashed = false, bool right = false}) {
      if (p < lo || p > hi) return;
      final paint = Paint()..color = col..strokeWidth = 1;
      if (dashed) {
        for (double x = 0; x < chartW; x += 8) {
          canvas.drawLine(Offset(x, y(p)), Offset(math.min(x + 4, chartW), y(p)), paint);
        }
      } else {
        canvas.drawLine(Offset(0, y(p)), Offset(chartW, y(p)), paint);
      }
      final tp = TextPainter(
        text: TextSpan(text: label, style: TextStyle(color: col, fontSize: 9, fontWeight: FontWeight.bold)),
        textDirection: TextDirection.ltr)..layout();
      tp.paint(canvas, Offset(right ? chartW - tp.width - 2 : 2, y(p) - tp.height - 1));
    }
    // HVN / LVN du profil de 5 jours (14/12), sous les niveaux de session ; étiquettes à droite
    final nb = a['nodes'] as Map?;
    for (final p in _nodeList(nb, 'hvn')) { level(p.toDouble(), _hvnColor, 'HVN', right: true); }
    for (final p in _nodeList(nb, 'lvn')) { level(p.toDouble(), _lvnColor, 'LVN', dashed: true, right: true); }
    for (final k in const ['vah', 'val', 'poc']) {
      final v = a[k] as num?;                    // absent sur une alerte LVN sans profil de session
      if (v != null) level(v.toDouble(), k == 'poc' ? AppColors.primary : AppColors.warning, k.toUpperCase());
    }
    level(stop, AppColors.error, 'STOP', dashed: true);
    level(fill, AppColors.textPrimary, 'ENTRY', dashed: true);
  }

  @override
  bool shouldRepaint(covariant _ChartPainter old) => old.snap != snap || old.a != a;
}

// ── État + marche / arrêt des alertes ─────────────────────────────────────────
class _StatusCard extends StatelessWidget {
  final CpState s;
  final CpNotifier ntf;
  const _StatusCard({required this.s, required this.ntf});

  @override
  Widget build(BuildContext context) {
    final age = s.lastScanAgeMin;
    final st = s.stats;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: AppColors.cardBackground,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: s.enabled ? AppColors.success.withValues(alpha: 0.5) : AppColors.surface, width: 1.5),
      ),
      child: Column(children: [
        Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          Icon(Icons.radar, color: s.enabled ? AppColors.success : AppColors.textSecondary, size: 30),
          const SizedBox(width: 10),
          Text(!s.loaded ? 'LOADING…' : (s.enabled ? 'ALERTS ON' : 'ALERTS OFF'),
            style: TextStyle(color: s.enabled ? AppColors.success : AppColors.textSecondary,
              fontSize: 17, fontWeight: FontWeight.bold)),
        ]),
        const SizedBox(height: 6),
        const Text('Alerts only — it never places a trade itself. Watches BTC & gold for VAH / VAL and LVN setups '
            'confirmed on M15 and records your answer.',
          textAlign: TextAlign.center, style: TextStyle(color: AppColors.textSecondary, fontSize: 11)),
        const SizedBox(height: 16),
        Row(children: [
          _Stat(label: 'Answered', value: '${st['answered'] ?? 0}/${st['goal'] ?? 100}'),
          _Stat(label: 'Take', value: '${(st['take'] as Map?)?['n'] ?? 0}', color: AppColors.success),
          _Stat(label: 'Skip', value: '${(st['skip'] as Map?)?['n'] ?? 0}'),
          _Stat(label: 'Missed', value: '${(st['missed'] as Map?)?['n'] ?? 0}', color: AppColors.textSecondary),
          _Stat(label: 'Last check',
            value: age == null ? '--' : '${age.toStringAsFixed(age < 10 ? 1 : 0)}m ago',
            color: (age != null && age > 5) ? AppColors.error : null),
        ]),
        const SizedBox(height: 16),
        ElevatedButton.icon(
          onPressed: (s.busy || !s.loaded) ? null : (s.enabled ? ntf.stop : ntf.start),
          icon: Icon(s.enabled ? Icons.notifications_off : Icons.notifications_active),
          label: Text(s.busy ? '…' : (s.enabled ? 'Turn alerts off' : 'Turn alerts on')),
          style: ElevatedButton.styleFrom(
            backgroundColor: s.enabled ? AppColors.surface : AppColors.success,
            foregroundColor: Colors.white,
            padding: const EdgeInsets.symmetric(horizontal: 30, vertical: 12),
          ),
        ),
      ]),
    );
  }
}

// ── Niveaux du moment ─────────────────────────────────────────────────────────
class _LevelsCard extends StatelessWidget {
  final CpState s;
  const _LevelsCard({required this.s});

  @override
  Widget build(BuildContext context) => _Card(
    title: '📊 Levels now',
    child: Column(children: [
      for (final sym in cpSymbols) _row(sym, s.symbolInfo[sym] ?? const {}),
      const SizedBox(height: 4),
      const Text('VAH / POC / VAL: previous session profile — compare with your TradingView Session Volume Profile '
          '(24 rows, 70% value area). Gold sessions run 17:00 → 17:00 New York; BTC sessions are UTC days.\n'
          'HVN / LVN: profile of the last 5 days, rebuilt at 00:00 UTC (rows of 0.05 × daily ATR). HVN = a volume peak '
          '(accepted price), LVN = the thin zone between two HVNs.\n'
          'Volume here is Exness tick volume, so levels can differ a little from your chart — tell me if they look wrong.',
        style: TextStyle(color: AppColors.textHint, fontSize: 10)),
    ]),
  );

  Widget _row(String sym, Map<String, dynamic> i) {
    final on = s.symbols.contains(sym);
    final check = (i['last_check'] as Map?)?.cast<String, dynamic>();
    final where = i['where'] as String?;
    final whereCol = switch (where) {
      'at VAH' || 'at VAL' => AppColors.warning,
      'above VAH' || 'below VAL' => AppColors.primary,
      _ => AppColors.textSecondary,
    };
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(spacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
          Text(cpLabels[sym] ?? sym, style: TextStyle(
            color: on ? AppColors.textPrimary : AppColors.textHint, fontWeight: FontWeight.bold, fontSize: 14)),
          Text(_price(i['price'] as num?), style: const TextStyle(color: AppColors.textPrimary, fontSize: 13)),
          if (where != null) Text(where, style: TextStyle(color: whereCol, fontSize: 12, fontWeight: FontWeight.w600)),
          if (!on) const Text('(off)', style: TextStyle(color: AppColors.textHint, fontSize: 11)),
        ]),
        const SizedBox(height: 2),
        Text('VAH ${_price(i['vah'] as num?)}   POC ${_price(i['poc'] as num?)}   VAL ${_price(i['val'] as num?)}',
          style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
        if (i['nodes'] is Map) ...[
          Text(_nodesText(i['nodes'] as Map), style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
          Text(_nearText(i['nodes'] as Map), style: const TextStyle(color: AppColors.textHint, fontSize: 10)),
        ],
        if (check != null)
          Text('last 15-min candle (${_localTime(check['t'] as int?)}): ${check['why']}',
            style: const TextStyle(color: AppColors.textHint, fontSize: 10)),
      ]),
    );
  }
}

// ── Progression vers la mesure (100 réponses) ────────────────────────────────
class _ProgressCard extends StatelessWidget {
  final CpState s;
  const _ProgressCard({required this.s});

  @override
  Widget build(BuildContext context) {
    final st = s.stats;
    final answered = (st['answered'] as num?)?.toInt() ?? 0;
    final goal = (st['goal'] as num?)?.toInt() ?? 100;
    Map<String, dynamic> g(String k) => (st[k] as Map?)?.cast<String, dynamic>() ?? const {};
    final take = g('take'), skip = g('skip');
    final real = g('real');
    final ready = ((take['resolved'] as num?) ?? 0) >= 30 && ((skip['resolved'] as num?) ?? 0) >= 30;
    return _Card(
      title: '🧪 Is your choice better than the plain rule?',
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        LinearProgressIndicator(
          value: goal > 0 ? (answered / goal).clamp(0, 1).toDouble() : 0,
          backgroundColor: AppColors.surface, color: AppColors.primary, minHeight: 6),
        const SizedBox(height: 6),
        Text('$answered of $goal answers', style: const TextStyle(color: AppColors.textSecondary, fontSize: 11)),
        const SizedBox(height: 8),
        _line('You took', take),
        _line('You skipped', skip),
        _line('No answer (missed)', g('missed')),
        _line('All setups (the plain rule)', g('all')),
        _line('  · VAH / VAL rule', ((st['by_setup'] as Map?)?['vahval'] as Map?)?.cast<String, dynamic>() ?? const {}),
        _line('  · LVN rule', ((st['by_setup'] as Map?)?['lvn'] as Map?)?.cast<String, dynamic>() ?? const {}),
        if ((real['n'] as num? ?? 0) > 0)
          Text('Your real trades: ${real['n']} with a result, ${_money((real['sum_usd'] as num?) ?? 0)}'
              '${real['avg_r'] != null ? ', ${_r(real['avg_r'] as num?)} per trade' : ''}',
            style: const TextStyle(color: AppColors.textPrimary, fontSize: 12)),
        const SizedBox(height: 6),
        Text(
          ready
            ? 'Difference so far: ${_r(((take['avg_r'] as num?) ?? 0) - ((skip['avg_r'] as num?) ?? 0))} per setup '
              '(taken minus skipped). Still a first look — the real check is at $goal answers.'
            : 'Each setup is followed as the tested rule would trade it (stop / POC / 24 h), whether you take it '
              'or not. If your "take" setups end clearly better than your "skip" setups, your judgement adds an '
              'edge. Too early to tell until about $goal answers.',
          style: const TextStyle(color: AppColors.textHint, fontSize: 10)),
      ]),
    );
  }

  Widget _line(String label, Map<String, dynamic> g) {
    final n = (g['n'] as num?) ?? 0, done = (g['resolved'] as num?) ?? 0;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: Text('$label: $n', style: const TextStyle(color: AppColors.textPrimary, fontSize: 12))),
        const SizedBox(width: 8),
        Flexible(child: Text(done > 0 ? '${_r(g['avg_r'] as num?)} avg · ${g['win_pct']}% win · $done finished' : 'no result yet',
          style: TextStyle(
            color: done == 0 ? AppColors.textHint
              : (((g['avg_r'] as num?) ?? 0) >= 0 ? AppColors.success : AppColors.error),
            fontSize: 11), textAlign: TextAlign.right)),
      ]),
    );
  }
}

// ── Réglages ──────────────────────────────────────────────────────────────────
class _SettingsCard extends StatelessWidget {
  final CpState s;
  final CpNotifier ntf;
  const _SettingsCard({required this.s, required this.ntf});

  @override
  Widget build(BuildContext context) => _Card(
    title: '⚙️ Settings',
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Wrap(spacing: 6, crossAxisAlignment: WrapCrossAlignment.center, children: [
        const Text('Markets', style: TextStyle(color: AppColors.textSecondary, fontSize: 13)),
        for (final sym in cpSymbols) Padding(
          padding: const EdgeInsets.only(left: 6),
          child: FilterChip(
            label: Text(cpLabels[sym] ?? sym),
            selected: s.symbols.contains(sym),
            selectedColor: AppColors.primary.withValues(alpha: 0.25),
            onSelected: s.busy ? null : (_) => ntf.toggleSymbol(sym),
          ),
        ),
      ]),
      const SizedBox(height: 8),
      Row(children: [
        const Expanded(child: Text('Risk per trade', style: TextStyle(color: AppColors.textSecondary, fontSize: 13))),
        Flexible(child: Text('${_pct(s.riskPct)} of the balance', textAlign: TextAlign.right,
          style: const TextStyle(color: AppColors.warning, fontWeight: FontWeight.bold, fontSize: 13))),
      ]),
      Row(children: [
        Expanded(child: Slider(
          value: s.riskPct.clamp(0.25, cpRiskMax).toDouble(), min: 0.25, max: cpRiskMax, divisions: 7,
          activeColor: AppColors.warning, inactiveColor: AppColors.surface, label: _pct(s.riskPct),
          onChanged: s.busy ? null : (v) { ntf.setRisk(v); },
        )),
        _NumberField(value: s.riskPct, suffix: '%', enabled: !s.busy, onChanged: ntf.setRisk),
      ]),
      const SizedBox(height: 4),
      Row(children: [
        const Expanded(child: Text('Your REAL account balance',
          style: TextStyle(color: AppColors.textSecondary, fontSize: 13))),
        _NumberField(value: s.balanceUsd, prefix: '\$', width: 110, enabled: !s.busy, onChanged: ntf.setBalance),
      ]),
      const SizedBox(height: 4),
      const Text('Used only to show the lot for each alert (the backend sees the demo account, not your real one). '
          'Stop at entry and 1% per trade: the two rules that protect the account.',
        style: TextStyle(color: AppColors.textHint, fontSize: 10)),
      if (s.dirty) ...[
        const SizedBox(height: 10),
        Row(mainAxisAlignment: MainAxisAlignment.end, children: [
          TextButton(onPressed: s.busy ? null : ntf.discard, child: const Text('Discard')),
          const SizedBox(width: 8),
          ElevatedButton(
            onPressed: s.busy ? null : ntf.save,
            style: ElevatedButton.styleFrom(backgroundColor: AppColors.primary, foregroundColor: Colors.black),
            child: const Text('Save'),
          ),
        ]),
      ],
    ]),
  );
}

// ── Notifications Telegram (02/11) ────────────────────────────────────────────
class _TelegramCard extends StatelessWidget {
  final CpState s;
  final CpNotifier ntf;
  const _TelegramCard({required this.s, required this.ntf});

  static const _hint = TextStyle(color: AppColors.textSecondary, fontSize: 12);

  String _hhmm(String? iso) {
    final t = iso == null ? null : DateTime.tryParse(iso)?.toLocal();
    if (t == null) return '--';
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(t.hour)}:${two(t.minute)}';
  }

  @override
  Widget build(BuildContext context) {
    final t = s.telegram;
    final configured = t['configured'] == true;
    final linked = t['linked'] == true;
    final bot = t['bot'] == null ? 'your bot' : '@${t['bot']}';
    final err = t['last_error'] as String?;
    return _Card(
      title: '📲 Telegram notifications',
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (!configured)
          const Text(
            '1. In Telegram, open @BotFather, send /newbot and pick a name and a username ending in "bot".\n'
            '2. BotFather replies with a token. On the PC, add one line to crypto_oracle-backend\\.env:\n'
            '      TELEGRAM_BOT_TOKEN=the token\n'
            '   No restart needed. Never share the token with anyone.\n'
            '3. Open your new bot in Telegram, tap Start, then tap "Link my phone" here.',
            style: _hint)
        else if (!linked)
          Text('Bot ready. Open $bot in Telegram, tap Start (or send any message), '
              'then tap "Link my phone" within 15 minutes.', style: _hint)
        else
          Text('✅ Linked to ${t['name'] ?? 'your phone'} via $bot. Each new setup is sent there at once '
              '(last message ${_hhmm(t['last_sent'] as String?)}).', style: _hint),
        if (err != null) ...[
          const SizedBox(height: 8),
          _Banner(text: 'Last Telegram error: $err', color: AppColors.warning),
        ],
        const SizedBox(height: 10),
        SizedBox(width: double.infinity, child: Wrap(spacing: 8, runSpacing: 6, alignment: WrapAlignment.end,
          children: [
            if (linked) ...[
              TextButton(onPressed: s.busy ? null : ntf.tgUnlink, child: const Text('Unlink')),
              OutlinedButton(onPressed: s.busy ? null : ntf.tgTest, child: const Text('Send test')),
            ],
            ElevatedButton(
              onPressed: s.busy || !configured ? null : ntf.tgLink,
              style: ElevatedButton.styleFrom(backgroundColor: AppColors.primary, foregroundColor: Colors.black),
              child: Text(linked ? 'Re-link' : 'Link my phone'),
            ),
          ])),
      ]),
    );
  }
}

class _NumberField extends StatefulWidget {
  final double value;
  final String? prefix, suffix;
  final double width;
  final bool enabled;
  /// Applique une valeur (bornée par le notifier) et retourne celle retenue.
  final double Function(double) onChanged;
  const _NumberField({required this.value, required this.onChanged, this.prefix, this.suffix,
    this.width = 72, this.enabled = true});
  @override
  State<_NumberField> createState() => _NumberFieldState();
}

class _NumberFieldState extends State<_NumberField> {
  final _text = TextEditingController();
  final _focus = FocusNode();

  @override
  void initState() {
    super.initState();
    _text.text = _fmt(widget.value);
    _focus.addListener(() { if (!_focus.hasFocus) _apply(); });
  }

  @override
  void didUpdateWidget(covariant _NumberField old) {
    super.didUpdateWidget(old);
    if (!_focus.hasFocus) _text.text = _fmt(widget.value);
  }

  @override
  void dispose() { _text.dispose(); _focus.dispose(); super.dispose(); }

  String _fmt(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : v.toString();

  void _apply() {
    final v = double.tryParse(_text.text.replaceAll(',', '.'));
    _text.text = _fmt(v == null ? widget.value : widget.onChanged(v));
  }

  @override
  Widget build(BuildContext context) => SizedBox(width: widget.width, child: TextField(
    controller: _text,
    focusNode: _focus,
    enabled: widget.enabled,
    keyboardType: const TextInputType.numberWithOptions(decimal: true),
    inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
    onSubmitted: (_) => _apply(),
    style: const TextStyle(color: AppColors.textPrimary, fontSize: 13),
    decoration: InputDecoration(prefixText: widget.prefix, suffixText: widget.suffix, isDense: true,
      border: const OutlineInputBorder()),
  ));
}

// ── Journal des alertes ───────────────────────────────────────────────────────
class _HistoryCard extends ConsumerWidget {
  final CpNotifier ntf;
  const _HistoryCard({required this.ntf});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final hist = ref.watch(cpAlertsProvider);
    return _Card(
      title: '📜 Alerts and your answers',
      child: hist.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Text('Error: $e', style: const TextStyle(color: AppColors.error)),
        data: (list) => list.isEmpty
          ? const Text('No alert yet.', style: TextStyle(color: AppColors.textSecondary, fontSize: 12))
          : Column(children: [for (final e in list.take(30)) _row(context, ref, (e as Map).cast<String, dynamic>())]),
      ),
    );
  }

  Widget _row(BuildContext context, WidgetRef ref, Map<String, dynamic> e) {
    final buy = e['side'] == 'buy';
    final d = e['decision'] as String?;
    final dCol = switch (d) {
      'take' => AppColors.success,
      'skip' => AppColors.textPrimary,
      'missed' => AppColors.textHint,
      _ => AppColors.warning,
    };
    final mech = e['mech_r'] as num?;
    final res = e['result_usd'] as num?;
    final reasons = ((e['reasons'] as List?) ?? const []).join(', ');
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text('#${e['id']} ${_localTime(e['bar_ts'] as int?)}  ${e['label']} '
              '${buy ? 'BUY' : 'SELL'} ${_isLvn(e) ? 'LVN' : (buy ? 'VAL' : 'VAH')}',
            style: const TextStyle(color: AppColors.textPrimary, fontSize: 12))),
          const SizedBox(width: 6),
          Text((d ?? 'waiting').toUpperCase(), style: TextStyle(color: dCol, fontSize: 11, fontWeight: FontWeight.bold)),
        ]),
        Row(children: [
          Expanded(child: Wrap(spacing: 10, children: [
            // résultat caché tant que la réponse est attendue : il ne doit pas l'influencer
            Text(d == null ? 'test: hidden until you answer'
                : mech == null ? 'test: running' : 'test: ${_r(mech)} (${e['mech_why']})',
              style: TextStyle(color: d == null || mech == null ? AppColors.textHint
                : (mech >= 0 ? AppColors.success : AppColors.error), fontSize: 11)),
            if (res != null)
              Text('real: ${_money(res)}', style: TextStyle(color: res >= 0 ? AppColors.success : AppColors.error,
                fontSize: 11, fontWeight: FontWeight.w600)),
          ])),
          if (d == 'take')
            TextButton(
              style: TextButton.styleFrom(visualDensity: VisualDensity.compact, padding: EdgeInsets.zero),
              onPressed: () => _resultDialog(context, ref, e['id'] as int, res),
              child: Text(res == null ? 'Add result' : 'Edit result', style: const TextStyle(fontSize: 11)),
            ),
        ]),
        if (reasons.isNotEmpty || (e['note'] as String?) != null)
          Text([if (reasons.isNotEmpty) reasons, if (e['note'] != null) '"${e['note']}"'].join(' · '),
            style: const TextStyle(color: AppColors.textHint, fontSize: 10)),
      ]),
    );
  }

  Future<void> _resultDialog(BuildContext context, WidgetRef ref, int id, num? current) async {
    final text = TextEditingController(text: current == null ? '' : current.abs().toString());
    var loss = (current ?? 0) < 0;
    final value = await showDialog<double>(
      context: context,
      builder: (ctx) => StatefulBuilder(builder: (ctx, set) => AlertDialog(
        backgroundColor: AppColors.cardBackground,
        title: Text('Real result of #$id', style: const TextStyle(color: AppColors.textPrimary, fontSize: 16)),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            ChoiceChip(label: const Text('Profit'), selected: !loss, onSelected: (_) => set(() => loss = false)),
            const SizedBox(width: 10),
            ChoiceChip(label: const Text('Loss'), selected: loss, onSelected: (_) => set(() => loss = true)),
          ]),
          const SizedBox(height: 10),
          TextField(
            controller: text,
            autofocus: true,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))],
            style: const TextStyle(color: AppColors.textPrimary),
            decoration: const InputDecoration(prefixText: '\$', hintText: 'amount in MT5, after costs',
              border: OutlineInputBorder(), isDense: true),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () {
              final v = double.tryParse(text.text.replaceAll(',', '.'));
              if (v != null) Navigator.pop(ctx, loss ? -v : v);
            },
            child: const Text('Save')),
        ],
      )),
    );
    if (value != null && await ntf.setResult(id, value)) ref.invalidate(cpAlertsProvider);
  }
}

// ── Règles ────────────────────────────────────────────────────────────────────
class _RulesCard extends StatelessWidget {
  const _RulesCard();
  @override
  Widget build(BuildContext context) => const _Card(
    title: '📏 How a setup is found (fixed, never tuned)',
    child: Text(
      '• Levels: VAH / POC / VAL of the previous session (24 rows, 70% value area).\n'
      '• SELL at VAH: a 15-min candle reaches VAH and closes back below it (above POC) with a rejection wick '
      'or a bearish engulfing. BUY at VAL: the mirror.\n'
      '• Stop beyond the last 2 candles; target the POC, at least 1R away.\n'
      '• One setup at a time per market; gold: nothing at the Monday open or 23:45–00:30 UTC.\n'
      '• This plain rule lost slightly over 3 years (BTC −0.03R, gold +0.01R per trade) — '
      'the question is whether YOUR choices among these setups do better.\n'
      '\nLVN setups (added 14/12):\n'
      '• HVN / LVN from the last 5 days\' profile (see "Levels now").\n'
      '• SELL at LVN: a 15-min candle opens below an LVN, reaches it and closes back below; stop = candle high '
      '+ 0.1 ATR; target = the HVN below. BUY at LVN: the mirror. Target at least 1R; closed after 24 h.\n'
      '• One LVN setup at a time per market (separate from VAH / VAL); each LVN once per side per day.\n'
      '• Tested on 14/12 before going live: −0.11R per trade over 7 years (BTC, ETH, gold), 20% winners. '
      'It runs because you asked for it — watch its line in the score above.',
      style: TextStyle(color: AppColors.textSecondary, fontSize: 11)),
  );
}

// ── petits widgets (même style que les autres onglets) ────────────────────────
class _Card extends StatelessWidget {
  final String title;
  final Widget child;
  const _Card({required this.title, required this.child});
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(color: AppColors.cardBackground, borderRadius: BorderRadius.circular(12)),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: const TextStyle(
        color: AppColors.textPrimary, fontWeight: FontWeight.bold, fontSize: 15)),
      const SizedBox(height: 8),
      child,
    ]),
  );
}

class _Banner extends StatelessWidget {
  final String text;
  final Color color;
  const _Banner({required this.text, required this.color});
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: color.withValues(alpha: 0.1),
      borderRadius: BorderRadius.circular(8),
      border: Border.all(color: color.withValues(alpha: 0.4)),
    ),
    child: Text(text, style: TextStyle(color: color, fontSize: 12)),
  );
}

class _Stat extends StatelessWidget {
  final String label, value;
  final Color? color;
  const _Stat({required this.label, required this.value, this.color});
  @override
  Widget build(BuildContext context) => Expanded(child: Column(children: [
    FittedBox(fit: BoxFit.scaleDown, child: Text(value,
      style: TextStyle(color: color ?? AppColors.textPrimary, fontSize: 15, fontWeight: FontWeight.bold))),
    const SizedBox(height: 2),
    Text(label, textAlign: TextAlign.center, style: const TextStyle(color: AppColors.textSecondary, fontSize: 10)),
  ]));
}
