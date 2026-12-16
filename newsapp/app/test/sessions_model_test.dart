import 'package:flutter_test/flutter_test.dart';
import 'package:gold_news_ai/core/models.dart';

void main() {
  test('sessions overview parses an open trade and a waiting market', () {
    final trade = {
      'id': 3, 'market': 'BTC', 'direction': 'SELL', 'session': 'LON', 'signal_time': '2026-12-15T09:15:00Z',
      'entry_time': '2026-12-15T09:15:00Z', 'entry': 45000.0, 'estimate': false, 'sl': 45300.0, 'tp': 44400.0,
      'r_planned': 2.0, 'sl_distance': 300.0, 'tp_distance': 600.0, 'close_by': '2026-12-15T17:15:00Z',
      'status': 'OPEN', 'result_r': null, 'closed_at': null, 'live': true,
    };
    final o = SessionsOverview.fromJson({
      'now': '2026-12-15T10:00:00Z',
      'windows': {
        'LON': {'open': true, 'start': '2026-12-15T08:00:00Z', 'end': '2026-12-15T12:00:00Z'},
        'NY': {'open': false, 'start': '2026-12-15T13:00:00Z', 'end': '2026-12-15T17:00:00Z'},
      },
      'scanned_at': '2026-12-15T09:57:00+00:00',
      'markets': [
        {'code': 'BTC', 'name': 'Bitcoin', 'delayed_min': 0, 'note': 'live', 'stage': 'WAITING_INDICATION', 'text': 'x',
         'price': 45100.0, 'decision': 'SELL', 'trade': trade, 'structure': {'1H': ['HL', 'HH'], '15m': ['LH']},
         'study': {'LON': {'n': 105, 'win': .486, 'avg_r': .304, 'test_n': 27, 'test_avg_r': .634}, 'NY': null}},
        {'code': 'SILVER', 'name': 'Silver', 'delayed_min': 10, 'note': 'f', 'stage': 'ERROR', 'text': 'down', 'decision': 'NO_TRADE', 'trade': null, 'study': null},
      ],
      'recent': [trade],
      'rule': 'r',
      'verdict': {'BTC': 'London positive'},
    });
    expect(o.markets.first.trade!.direction, 'SELL');
    expect(o.markets.first.london!.n, 105);
    expect(o.markets.first.newYork, isNull);
    expect(o.markets.last.trade, isNull);
    expect(o.windows['LON']!.open, true);
    expect(o.recent.single.sessionName, 'London');
    expect(o.markets.first.structure['1H'], ['HL', 'HH']);
    expect(o.markets.last.structure, isEmpty);
  });
}
