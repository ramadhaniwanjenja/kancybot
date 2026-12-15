import 'package:flutter_test/flutter_test.dart';
import 'package:gold_news_ai/core/session_time.dart';

void main() {
  test('windows follow local time through daylight saving', () {
    expect(sessionAt(DateTime.utc(2026, 1, 5, 8, 30)), 'LON'); // 08:30 London, winter
    expect(sessionAt(DateTime.utc(2026, 7, 1, 7, 30)), 'LON'); // 08:30 London, summer
    expect(sessionAt(DateTime.utc(2026, 7, 1, 6, 30)), null);
    expect(sessionAt(DateTime.utc(2026, 1, 5, 13, 30)), 'NY'); // 08:30 New York, winter
    expect(sessionAt(DateTime.utc(2026, 7, 1, 12, 30)), 'NY'); // 08:30 New York, summer
    expect(sessionAt(DateTime.utc(2026, 1, 5, 17, 0)), null);
    expect(sessionCheckDue(DateTime.utc(2026, 1, 5, 17, 20)), true); // 20 min after New York closed
  });
}
