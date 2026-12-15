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
