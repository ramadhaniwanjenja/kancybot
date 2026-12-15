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
}
