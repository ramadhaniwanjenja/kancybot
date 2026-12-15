import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:workmanager/workmanager.dart';

import '../core/api.dart';
import '../core/config.dart';
import '../core/session_time.dart';
import '../core/storage.dart';

final _local = FlutterLocalNotificationsPlugin();
const _channel = AndroidNotificationDetails('signals', 'Gold signals',
    channelDescription: 'New gold news signals', importance: Importance.high, priority: Priority.high);
const _task = 'gold-news-signal-check';

Future<void> initLocalNotifications() async {
  await _local.initialize(settings: const InitializationSettings(android: AndroidInitializationSettings('@mipmap/ic_launcher')));
}

Future<void> showLocal(int id, String title, String body) =>
    _local.show(id: id, title: title, body: body, notificationDetails: const NotificationDetails(android: _channel));

/// Background check, run by Android's WorkManager about every 15 minutes
/// (the shortest period Android allows). Works without Firebase.
@pragma('vm:entry-point')
void backgroundDispatcher() {
  Workmanager().executeTask((task, input) async {
    try {
      await initLocalNotifications();
      if (await Store.token() == null) return true;
      final now = DateTime.now();
      // News signals: hourly is enough (they arrive 6 hours early).
      final lastNews = await Store.lastNewsCheck();
      if (lastNews == null || now.difference(lastNews) >= const Duration(minutes: 55)) {
        final since = DateTime.tryParse(await Store.lastSeen() ?? '') ?? now.subtract(const Duration(hours: 6));
        final fresh = await api.feed(since);
        for (final s in fresh) {
          final tail = s.confidence != null ? '${(s.confidence! * 100).round()}% confidence' : (s.headline ?? '');
          final move = s.moveLabel != null ? ' · ${s.moveLabel}' : '';
          await showLocal(s.id, 'GOLD ${s.decision}: ${s.eventType}', '$tail$move');
        }
        if (fresh.isNotEmpty) await Store.setLastSeen(fresh.last.publishedAt!.toUtc().toIso8601String());
        await Store.setLastNewsCheck(now);
      }
      // Session signals: every check (15 min), but only around the London / New York windows.
      if (await Store.sessionAlerts() && sessionCheckDue(now)) {
        final after = await Store.lastSessionId();
        final fresh = await api.sessionFeed(after);
        for (final t in fresh) {
          // The first run after install only records where we are; it does not replay old signals.
          if (after > 0) {
            await showLocal(100000 + t.id, '${t.market} ${t.direction} (${t.sessionName})',
                'Entry ~${t.entry.toStringAsFixed(2)} · SL ${t.sl.toStringAsFixed(2)} · TP ${t.tp.toStringAsFixed(2)} · close within 8h');
          }
        }
        if (fresh.isNotEmpty) await Store.setLastSessionId(fresh.last.id);
      }
      return true;
    } catch (_) {
      return true; // a failed check must not make Android back off for hours; the next one retries
    }
  });
}

Future<void> startSignalChecks() async {
  await Workmanager().initialize(backgroundDispatcher);
  await Workmanager().registerPeriodicTask(_task, _task,
      // Every 15 min (Android's minimum). The news feed is still asked only hourly and the
      // session feed only around the London / New York windows, to save the free tunnel's
      // monthly allowance (see docs/09-RUNNING-ON-YOUR-PC.md).
      frequency: const Duration(minutes: 15),
      constraints: Constraints(networkType: NetworkType.connected),
      existingWorkPolicy: ExistingPeriodicWorkPolicy.update);
}

Future<void> stopSignalChecks() => Workmanager().cancelByUniqueName(_task);

Future<void> requestPermission() async {
  await _local
      .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
      ?.requestNotificationsPermission();
}

/// Optional Firebase push (configured at build time). Falls back silently.
Future<void> initPush() async {
  if (!fcmConfigured) return;
  try {
    await Firebase.initializeApp(
        options: const FirebaseOptions(
            apiKey: fcmApiKey, appId: fcmAppId, messagingSenderId: fcmSenderId, projectId: fcmProjectId));
    // ignore: deprecated_member_use
    final token = await FirebaseMessaging.instance.getToken();
    if (token != null) await api.registerDevice(token);
    FirebaseMessaging.onMessage.listen((m) {
      final n = m.notification;
      if (n != null) showLocal(m.hashCode, n.title ?? 'Gold News AI', n.body ?? '');
    });
  } catch (_) {
    // Push is an extra; the background check still runs.
  }
}
