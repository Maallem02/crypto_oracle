import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/dio_client.dart';

// ── Co-pilote Volume Profile (2026-11-01) ────────────────────────────────────
// Étape 1 du plan « co-pilote d'abord » : le backend guette les configurations
// VAH / VAL confirmées en M15 sur BTC et l'or et les affiche ici ; l'utilisateur
// répond « Take » ou « Skip » dans les 30 min. AUCUN ordre n'est passé.
// Endpoints : /trading/cp/*. Notifications Telegram (02/11) : /trading/cp/telegram/*.

const cpSymbols = ['BTC', 'XAUUSD'];
const cpLabels = {'BTC': 'BTC', 'XAUUSD': 'GOLD'};
const cpRiskMin = 0.1;
const cpRiskMax = 2.0;
const cpBalanceMin = 10.0;
const cpBalanceMax = 1000000.0;

// Onglet demandé / affiché dans l'écran Bot (0 = Co-pilot). Le bandeau d'alerte
// de MainShell s'en sert pour ouvrir directement le co-pilote.
final botTabProvider = StateProvider<int>((ref) => 0);

class CpState {
  final bool loaded;
  final bool enabled;
  final double? lastScanAgeMin;
  final String? lastError;
  final Map<String, Map<String, dynamic>> symbolInfo;   // prix, VAH / POC / VAL, dernier verdict
  final List<Map<String, dynamic>> pending;             // alertes qui attendent une réponse
  final Map<String, dynamic> stats;
  final List<String> reasons;
  final Map<String, dynamic> telegram;                  // configured, linked, name, bot, last_error

  // réglages (éditables)
  final List<String> symbols;
  final double riskPct;
  final double balanceUsd;

  final bool dirty;
  final bool busy;
  final String? error;
  final String? notice;
  final DateTime? updatedAt;

  const CpState({
    this.loaded       = false,
    this.enabled      = true,
    this.lastScanAgeMin,
    this.lastError,
    this.symbolInfo   = const {},
    this.pending      = const [],
    this.stats        = const {},
    this.reasons      = const [],
    this.telegram     = const {},
    this.symbols      = const ['BTC', 'XAUUSD'],
    this.riskPct      = 1.0,
    this.balanceUsd   = 100.0,
    this.dirty        = false,
    this.busy         = false,
    this.error,
    this.notice,
    this.updatedAt,
  });

  CpState copyWith({
    List<String>? symbols,
    double? riskPct,
    double? balanceUsd,
    bool? dirty,
    bool? busy,
    String? error,
    String? notice,
  }) => CpState(
    loaded:         loaded,
    enabled:        enabled,
    lastScanAgeMin: lastScanAgeMin,
    lastError:      lastError,
    symbolInfo:     symbolInfo,
    pending:        pending,
    stats:          stats,
    reasons:        reasons,
    telegram:       telegram,
    symbols:        symbols    ?? this.symbols,
    riskPct:        riskPct    ?? this.riskPct,
    balanceUsd:     balanceUsd ?? this.balanceUsd,
    dirty:          dirty      ?? this.dirty,
    busy:           busy       ?? this.busy,
    error:          error,      // null = effacée à chaque changement d'état
    notice:         notice,
    updatedAt:      updatedAt,
  );
}

String _errText(Object e) {
  if (e is DioException) {
    final data = e.response?.data;
    if (data is Map && data['detail'] != null) return data['detail'].toString();
    return e.message ?? e.toString();
  }
  return e.toString();
}

class CpNotifier extends StateNotifier<CpState> {
  Dio get _dio => DioClient.create();

  CpNotifier() : super(const CpState()) {
    refresh();
  }

  /// Applique un /cp/status. Une saisie de réglages en cours (dirty) est conservée.
  CpState _fromStatus(Map<String, dynamic> d, {bool keepEdits = true}) {
    final st   = (d['settings'] as Map?)?.cast<String, dynamic>() ?? {};
    final info = <String, Map<String, dynamic>>{};
    ((d['symbols'] as Map?) ?? {}).forEach((k, v) => info[k as String] = (v as Map).cast<String, dynamic>());
    final keep = keepEdits && state.dirty;
    return CpState(
      loaded:         true,
      enabled:        d['enabled'] as bool? ?? false,
      lastScanAgeMin: (d['last_scan_age_min'] as num?)?.toDouble(),
      lastError:      d['last_error'] as String?,
      symbolInfo:     info,
      pending:        ((d['pending'] as List?) ?? const [])
          .map((e) => (e as Map).cast<String, dynamic>()).toList(),
      stats:          (d['stats'] as Map?)?.cast<String, dynamic>() ?? const {},
      reasons:        ((d['reasons'] as List?) ?? const []).cast<String>(),
      telegram:       (d['telegram'] as Map?)?.cast<String, dynamic>() ?? const {},
      symbols:        keep ? state.symbols : ((st['symbols'] as List?)?.cast<String>() ?? const []),
      riskPct:        keep ? state.riskPct : (st['risk_pct'] as num?)?.toDouble() ?? 1.0,
      balanceUsd:     keep ? state.balanceUsd : (st['balance_usd'] as num?)?.toDouble() ?? 100.0,
      dirty:          keep,
      updatedAt:      DateTime.now(),
    );
  }

  bool _refreshing = false;

  /// Aussi appelé toutes les 30 s par le rafraîchissement auto (MainShell).
  Future<void> refresh() async {
    if (_refreshing || state.busy) return;
    _refreshing = true;
    try {
      final r = await _dio.get('/trading/cp/status');
      state = _fromStatus((r.data as Map).cast<String, dynamic>());
    } catch (e) {
      state = state.copyWith(error: 'Co-pilot unreachable: ${_errText(e)}');
    } finally {
      _refreshing = false;
    }
  }

  Future<void> start() => _post('/trading/cp/start', null, null);
  Future<void> stop()  => _post('/trading/cp/stop', null, null);

  /// Réponse à une alerte : une seule, non modifiable (décision prise sans connaître la suite).
  Future<bool> decide(int id, String decision, List<String> reasons, String note) =>
      _post('/trading/cp/decide', {'id': id, 'decision': decision, 'reasons': reasons, 'note': note},
        decision == 'take' ? 'Saved: TAKE #$id — place it yourself with the stop shown' : 'Saved: SKIP #$id');

  /// Résultat réel en $ d'une alerte prise (négatif = perte).
  Future<bool> setResult(int id, double usd) =>
      _post('/trading/cp/result', {'id': id, 'profit_usd': usd}, 'Result saved for #$id');

  /// Relie le téléphone qui vient d'écrire au bot Telegram. Depuis l'app web, son
  /// adresse devient le lien « Open the app » des alertes.
  Future<bool> tgLink() => _post('/trading/cp/telegram/link',
      {'app_url': kIsWeb ? '${Uri.base.origin}${Uri.base.path}' : null},
      'Telegram linked — check your phone for the confirmation', errPrefix: 'Telegram');
  Future<bool> tgTest()   => _post('/trading/cp/telegram/test', null, 'Test sent — check Telegram', errPrefix: 'Telegram');
  Future<bool> tgUnlink() => _post('/trading/cp/telegram/unlink', null, 'Telegram unlinked', errPrefix: 'Telegram');

  Future<bool> _post(String path, Map<String, dynamic>? body, String? okText, {String errPrefix = 'Not saved'}) async {
    state = state.copyWith(busy: true);
    try {
      final r = await _dio.post(path, data: body);
      state = _fromStatus((r.data as Map).cast<String, dynamic>()).copyWith(busy: false, notice: okText);
      return true;
    } catch (e) {
      state = state.copyWith(busy: false, error: '$errPrefix: ${_errText(e)}');
      return false;
    }
  }

  void toggleSymbol(String sym) {
    final list = List<String>.from(state.symbols);
    list.contains(sym) ? list.remove(sym) : list.add(sym);
    state = state.copyWith(symbols: list, dirty: true);
  }

  /// Bornée à 0.1-2 %, arrondie à 0.01. Retourne la valeur retenue.
  double setRisk(double v) {
    final r = (v.clamp(cpRiskMin, cpRiskMax) * 100).round() / 100;
    state = state.copyWith(riskPct: r, dirty: true);
    return r;
  }

  /// Solde du compte RÉEL (le backend ne voit que le démo), pour la taille conseillée.
  double setBalance(double v) {
    final b = (v.clamp(cpBalanceMin, cpBalanceMax) * 100).round() / 100;
    state = state.copyWith(balanceUsd: b, dirty: true);
    return b;
  }

  Future<void> save() async {
    state = state.copyWith(busy: true);
    try {
      final r = await _dio.post('/trading/cp/settings', data: {
        'symbols': state.symbols,
        'risk_pct': state.riskPct,
        'balance_usd': state.balanceUsd,
      });
      state = _fromStatus((r.data as Map).cast<String, dynamic>(), keepEdits: false)
          .copyWith(busy: false, notice: 'Saved — used for the next alert');
    } catch (e) {
      state = state.copyWith(busy: false, error: 'Not saved: ${_errText(e)}');
    }
  }

  Future<void> discard() async {
    state = state.copyWith(dirty: false);
    await refresh();
  }
}

final cpProvider = StateNotifierProvider<CpNotifier, CpState>((ref) => CpNotifier());

// Journal des alertes : décision, résultat du test, résultat réel.
final cpAlertsProvider = StreamProvider.autoDispose<List>((ref) async* {
  final dio = DioClient.create();
  while (true) {
    try {
      final r = await dio.get('/trading/cp/alerts', queryParameters: {'limit': 30});
      yield r.data['alerts'] as List;
    } catch (_) {
      yield [];
    }
    await Future.delayed(const Duration(seconds: 30));
  }
});
