import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'config.dart';

/// The login token is kept in Android's encrypted storage (Keystore-backed).
class Store {
  static const _s = FlutterSecureStorage();

  static Future<String?> token() => _s.read(key: 'token');
  static Future<void> setToken(String? t) => t == null ? _s.delete(key: 'token') : _s.write(key: 'token', value: t);

  static Future<String> server() async => (await _s.read(key: 'server')) ?? defaultApiBase;
  static Future<void> setServer(String url) => _s.write(key: 'server', value: url);

  /// Newest published_at the user has been notified about (background check).
  static Future<String?> lastSeen() => _s.read(key: 'last_seen');
  static Future<void> setLastSeen(String iso) => _s.write(key: 'last_seen', value: iso);

  /// Newest session signal id the user has been notified about.
  static Future<int> lastSessionId() async => int.tryParse(await _s.read(key: 'last_session_id') ?? '') ?? 0;
  static Future<void> setLastSessionId(int id) => _s.write(key: 'last_session_id', value: '$id');

  /// When the news feed was last checked (it is checked hourly; sessions every 15 min).
  static Future<DateTime?> lastNewsCheck() async => DateTime.tryParse(await _s.read(key: 'last_news_check') ?? '');
  static Future<void> setLastNewsCheck(DateTime t) => _s.write(key: 'last_news_check', value: t.toUtc().toIso8601String());

  /// Session signal notifications on this phone (on by default).
  static Future<bool> sessionAlerts() async => (await _s.read(key: 'session_alerts')) != 'off';
  static Future<void> setSessionAlerts(bool on) => _s.write(key: 'session_alerts', value: on ? 'on' : 'off');
}
