DateTime? _dt(dynamic v) => v == null ? null : DateTime.parse(v as String).toLocal();
double? _d(dynamic v) => v == null ? null : (v as num).toDouble();

class Me {
  final int id;
  final String email, name, role, status;
  final bool notificationsEnabled;
  Me.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        email = j['email'],
        name = j['name'],
        role = j['role'],
        status = j['status'],
        notificationsEnabled = j['notifications_enabled'] ?? true;
  bool get canSeeSignals => status == 'APPROVED' || role == 'ADMIN';
  bool get isAdmin => role == 'ADMIN';
}

class AdminUser {
  final int id;
  final String email, name, role, status;
  final DateTime? createdAt, lastLoginAt;
  AdminUser.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        email = j['email'],
        name = j['name'],
        role = j['role'],
        status = j['status'],
        createdAt = _dt(j['created_at']),
        lastLoginAt = _dt(j['last_login_at']);
}

class EventItem {
  final String key, type, title, signalStatus;
  final DateTime release, analysis;
  final String? referenceMonth, decision;
  final int? signalId;
  final Map<String, dynamic>? forecast, previous;
  EventItem.fromJson(Map<String, dynamic> j)
      : key = j['key'],
        type = j['type'],
        title = j['title'],
        signalStatus = j['signal_status'],
        release = _dt(j['release_utc'])!,
        analysis = _dt(j['analysis_utc'])!,
        referenceMonth = j['reference_month'],
        decision = j['decision'],
        signalId = j['signal_id'],
        forecast = (j['forecast'] as Map?)?.cast<String, dynamic>(),
        previous = (j['previous'] as Map?)?.cast<String, dynamic>();
}

class Outcome {
  final double? goldReturn, goldAtSignal, goldAfter;
  final bool? decisionCorrect, shadowCorrect;
  Outcome.fromJson(Map<String, dynamic> j)
      : goldReturn = _d(j['gold_return']),
        goldAtSignal = _d(j['gold_at_signal']),
        goldAfter = _d(j['gold_after']),
        decisionCorrect = j['decision_correct'],
        shadowCorrect = j['shadow_correct'];
}

class SignalSummary {
  final int id;
  final String eventKey, eventType, eventTitle, decision, confidenceStatus;
  final String? headline, summary, bias;
  final double? confidence;
  final DateTime release;
  final DateTime? generatedAt, publishedAt;
  final Outcome? outcome;
  final Map<String, dynamic>? report;

  SignalSummary.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        eventKey = j['event_key'],
        eventType = j['event_type'],
        eventTitle = j['event_title'],
        decision = j['decision'] ?? 'NO_TRADE',
        confidenceStatus = j['confidence_status'] ?? 'UNVALIDATED',
        headline = j['headline'],
        summary = j['summary'],
        bias = j['bias'],
        confidence = _d(j['confidence']),
        release = _dt(j['release_utc'])!,
        generatedAt = _dt(j['generated_at']),
        publishedAt = _dt(j['published_at']),
        outcome = j['outcome'] == null ? null : Outcome.fromJson((j['outcome'] as Map).cast<String, dynamic>()),
        report = (j['report'] as Map?)?.cast<String, dynamic>();

  String get decisionLabel => switch (decision) { 'BUY' => 'BUY GOLD', 'SELL' => 'SELL GOLD', _ => 'NO TRADE' };
  String get confidenceLabel => confidence == null ? 'No confidence figure' : '${(confidence! * 100).round()}% CONFIDENCE';

  /// 'sustained', 'wick', 'choppy' or null (older signals).
  String? get moveKind => (report?['move'] as Map?)?['kind'] as String?;
  String? get moveLabel => switch (moveKind) {
        'sustained' => 'Likely sustained move',
        'wick' => 'Likely wick (spike, then reversal)',
        'choppy' => 'Likely choppy, two-way',
        _ => null,
      };
}

class Performance {
  final int signals, noTrade, directionalCalls, directionalCorrect, shadowTracked, shadowCorrect;
  Performance.fromJson(Map<String, dynamic> j)
      : signals = j['signals'],
        noTrade = j['no_trade'],
        directionalCalls = j['directional_calls'],
        directionalCorrect = j['directional_correct'],
        shadowTracked = j['shadow_tracked'],
        shadowCorrect = j['shadow_correct'];
}

// ---- London / New York session signals (ICC, 1H analysis, 15m entry)

class SessionTrade {
  final int id;
  final String market, direction, session, status;
  final DateTime signalTime, entryTime, closeBy;
  final double entry, sl, tp, rPlanned, slDistance, tpDistance;
  final double? resultR;
  final bool estimate, live;
  SessionTrade.fromJson(Map<String, dynamic> j)
      : id = j['id'],
        market = j['market'],
        direction = j['direction'],
        session = j['session'],
        status = j['status'],
        signalTime = _dt(j['signal_time'])!,
        entryTime = _dt(j['entry_time'])!,
        closeBy = _dt(j['close_by'])!,
        entry = _d(j['entry'])!,
        sl = _d(j['sl'])!,
        tp = _d(j['tp'])!,
        rPlanned = _d(j['r_planned'])!,
        slDistance = _d(j['sl_distance'])!,
        tpDistance = _d(j['tp_distance'])!,
        resultR = _d(j['result_r']),
        estimate = j['estimate'] ?? false,
        live = j['live'] ?? false;
  String get sessionName => session == 'LON' ? 'London' : 'New York';
}

class SessionStat {
  final int n, testN;
  final double win, avgR, testAvgR;
  SessionStat.fromJson(Map<String, dynamic> j)
      : n = j['n'] ?? 0,
        testN = j['test_n'] ?? 0,
        win = _d(j['win']) ?? 0,
        avgR = _d(j['avg_r']) ?? 0,
        testAvgR = _d(j['test_avg_r']) ?? 0;
}

class MarketState {
  final String code, name, stage, text, decision, note;
  final int delayedMin;
  final double? price;
  final SessionTrade? trade;
  final SessionStat? london, newYork;
  final Map<String, dynamic>? recent;
  /// Last swing labels, e.g. {'1H': ['HL', 'HH'], '15m': ['LH', 'LL']}.
  final Map<String, List<String>> structure;
  MarketState.fromJson(Map<String, dynamic> j)
      : code = j['code'],
        name = j['name'],
        stage = j['stage'] ?? '',
        text = j['text'] ?? '',
        decision = j['decision'] ?? 'NO_TRADE',
        note = j['note'] ?? '',
        delayedMin = j['delayed_min'] ?? 0,
        price = _d(j['price']),
        trade = j['trade'] == null ? null : SessionTrade.fromJson((j['trade'] as Map).cast<String, dynamic>()),
        london = j['study']?['LON'] == null ? null : SessionStat.fromJson((j['study']['LON'] as Map).cast<String, dynamic>()),
        newYork = j['study']?['NY'] == null ? null : SessionStat.fromJson((j['study']['NY'] as Map).cast<String, dynamic>()),
        recent = (j['recent'] as Map?)?.cast<String, dynamic>(),
        structure = ((j['structure'] ?? {}) as Map)
            .map((k, v) => MapEntry(k as String, (v as List).map((e) => '$e').toList()));
}

class SessionWindow {
  final bool open;
  final DateTime start, end;
  SessionWindow.fromJson(Map<String, dynamic> j)
      : open = j['open'] ?? false,
        start = _dt(j['start'])!,
        end = _dt(j['end'])!;
}

class SessionsOverview {
  final List<MarketState> markets;
  final List<SessionTrade> recent;
  final Map<String, SessionWindow> windows;
  final Map<String, dynamic> verdict;
  final String rule;
  final DateTime? scannedAt;
  SessionsOverview.fromJson(Map<String, dynamic> j)
      : markets = (j['markets'] as List).map((e) => MarketState.fromJson((e as Map).cast<String, dynamic>())).toList(),
        recent = (j['recent'] as List).map((e) => SessionTrade.fromJson((e as Map).cast<String, dynamic>())).toList(),
        windows = (j['windows'] as Map).map((k, v) => MapEntry(k as String, SessionWindow.fromJson((v as Map).cast<String, dynamic>()))),
        verdict = ((j['verdict'] ?? {}) as Map).cast<String, dynamic>(),
        rule = j['rule'] ?? '',
        scannedAt = _dt(j['scanned_at']);
}
