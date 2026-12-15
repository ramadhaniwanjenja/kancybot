import 'package:flutter_test/flutter_test.dart';
import 'package:gold_news_ai/core/models.dart';

void main() {
  test('NO TRADE signal without confidence says so, never shows a percentage', () {
    final s = SignalSummary.fromJson({
      'id': 1, 'event_key': 'PPI-20261215', 'event_type': 'PPI', 'event_title': 'US Producer Price Index',
      'release_utc': '2026-12-15T13:30:00Z', 'decision': 'NO_TRADE', 'confidence': null,
      'confidence_status': 'UNVALIDATED', 'headline': 'NO TRADE: x', 'generated_at': '2026-12-15T11:30:00Z',
      'published_at': '2026-12-15T11:31:00Z', 'outcome': null,
    });
    expect(s.decisionLabel, 'NO TRADE');
    expect(s.confidenceLabel, isNot(contains('%')));
    expect(s.release.isUtc, isFalse); // converted to the phone's local time
    expect(s.release.toUtc(), DateTime.utc(2026, 12, 15, 13, 30));
  });

  test('validated BUY shows its measured percentage', () {
    final s = SignalSummary.fromJson({
      'id': 2, 'event_key': 'NFP-20270108', 'event_type': 'NFP', 'event_title': 'US Non-Farm Payrolls',
      'release_utc': '2027-01-08T13:30:00Z', 'decision': 'BUY', 'confidence': 0.66,
      'confidence_status': 'VALIDATED',
      'outcome': {'gold_return': 0.004, 'decision_correct': true, 'shadow_correct': true},
    });
    expect(s.decisionLabel, 'BUY GOLD');
    expect(s.confidenceLabel, '66% CONFIDENCE');
    expect(s.outcome!.decisionCorrect, isTrue);
  });

  test('event and user parsing', () {
    final e = EventItem.fromJson({
      'key': 'CPI-20270113', 'type': 'CPI', 'title': 'US Consumer Price Index', 'signal_status': 'SCHEDULED',
      'release_utc': '2027-01-13T13:30:00Z', 'analysis_utc': '2027-01-13T11:30:00Z', 'forecast': {'cpi_mm': 0.2},
    });
    expect(e.release.difference(e.analysis), const Duration(hours: 2));
    final pending = Me.fromJson({'id': 1, 'email': 'a@b.c', 'name': 'A', 'role': 'USER', 'status': 'PENDING'});
    expect(pending.canSeeSignals, isFalse);
    final admin = Me.fromJson({'id': 2, 'email': 'x@b.c', 'name': 'X', 'role': 'ADMIN', 'status': 'APPROVED'});
    expect(admin.canSeeSignals, isTrue);
    expect(admin.isAdmin, isTrue);
    expect(pending.isAdmin, isFalse);
  });

  test('signal move type and admin user parsing', () {
    final s = SignalSummary.fromJson({
      'id': 3, 'event_key': 'NFP-20270108', 'event_type': 'NFP', 'event_title': 'Nonfarm Payrolls', 'decision': 'SELL',
      'confidence_status': 'MEASURED', 'confidence': 0.46, 'release_utc': '2027-01-08T13:30:00Z',
      'report': {'move': {'kind': 'wick'}},
    });
    expect(s.confidenceLabel, '46% CONFIDENCE');
    expect(s.moveLabel, 'Likely wick (spike, then reversal)');
    final u = AdminUser.fromJson({'id': 5, 'email': 'p@q.r', 'name': 'P', 'role': 'USER', 'status': 'PENDING',
        'created_at': '2026-12-15T10:00:00Z', 'last_login_at': null});
    expect(u.status, 'PENDING');
    expect(u.lastLoginAt, isNull);
  });
}
