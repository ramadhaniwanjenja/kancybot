/// London (08:00-12:00 London time) and New York (08:00-12:00 New York time) windows,
/// worked out from UTC with the two countries' daylight-saving rules (no time-zone database).
library;

DateTime _nthSunday(int y, int m, int n) {
  var d = DateTime.utc(y, m, 1);
  while (d.weekday != DateTime.sunday) {
    d = d.add(const Duration(days: 1));
  }
  return d.add(Duration(days: 7 * (n - 1)));
}

DateTime _lastSunday(int y, int m) {
  var d = DateTime.utc(y, m + 1, 1).subtract(const Duration(days: 1));
  while (d.weekday != DateTime.sunday) {
    d = d.subtract(const Duration(days: 1));
  }
  return d;
}

/// UK summer time: last Sunday of March 01:00 UTC to last Sunday of October 01:00 UTC.
bool ukSummer(DateTime utc) {
  final s = _lastSunday(utc.year, 3).add(const Duration(hours: 1));
  final e = _lastSunday(utc.year, 10).add(const Duration(hours: 1));
  return !utc.isBefore(s) && utc.isBefore(e);
}

/// US daylight time: second Sunday of March 07:00 UTC to first Sunday of November 06:00 UTC.
bool usSummer(DateTime utc) {
  final s = _nthSunday(utc.year, 3, 2).add(const Duration(hours: 7));
  final e = _nthSunday(utc.year, 11, 1).add(const Duration(hours: 6));
  return !utc.isBefore(s) && utc.isBefore(e);
}

int londonHour(DateTime utc) => (utc.hour + (ukSummer(utc) ? 1 : 0)) % 24;
int newYorkHour(DateTime utc) => (utc.hour - (usSummer(utc) ? 4 : 5)) % 24;

/// 'LON', 'NY' or null. New York wins the rare overlap, as on the server.
String? sessionAt(DateTime t) {
  final utc = t.toUtc();
  final ny = newYorkHour(utc), lon = londonHour(utc);
  if (ny >= 8 && ny < 12) return 'NY';
  if (lon >= 8 && lon < 12) return 'LON';
  return null;
}

/// True inside a window or up to 30 minutes after one closes (a trigger at the close is
/// published a little later, especially on the 10-minute delayed futures feed).
bool sessionCheckDue(DateTime now) =>
    sessionAt(now) != null || sessionAt(now.subtract(const Duration(minutes: 30))) != null;
