import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api.dart';
import '../../core/models.dart';
import '../../core/storage.dart';
import '../../notifications/notifications.dart';

/// Signed-in user, or null. Drives which screen the app shows.
class AuthNotifier extends AsyncNotifier<Me?> {
  @override
  Future<Me?> build() async {
    if (await Store.token() == null) return null;
    try {
      final me = await api.me();
      if (me.canSeeSignals && me.notificationsEnabled) await _enableAlerts();
      return me;
    } on ApiException catch (e) {
      if (e.status == 401) {
        await Store.setToken(null);
        return null;
      }
      rethrow;
    }
  }

  Future<void> login(String email, String password) async {
    final me = await api.login(email, password);
    if (me.canSeeSignals && me.notificationsEnabled) await _enableAlerts();
    state = AsyncData(me);
  }

  Future<void> refreshMe() async {
    state = await AsyncValue.guard(build);
  }

  Future<void> setNotifications(bool on) async {
    final me = await api.setNotifications(on);
    on ? await _enableAlerts() : await stopSignalChecks();
    state = AsyncData(me);
  }

  Future<void> logout() async {
    await stopSignalChecks();
    await Store.setToken(null);
    state = const AsyncData(null);
  }

  Future<void> _enableAlerts() async {
    await requestPermission();
    await Store.setLastSeen(DateTime.now().toUtc().toIso8601String());
    await startSignalChecks();
    await initPush();
  }
}

final authProvider = AsyncNotifierProvider<AuthNotifier, Me?>(AuthNotifier.new);
