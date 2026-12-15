import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api.dart';
import 'models.dart';

final eventsProvider = FutureProvider.autoDispose<List<EventItem>>((ref) => api.events());
final latestProvider = FutureProvider.autoDispose<SignalSummary?>((ref) => api.latest());
final historyProvider = FutureProvider.autoDispose<List<SignalSummary>>((ref) => api.history());
final performanceProvider = FutureProvider.autoDispose<Performance>((ref) => api.performance());
final signalProvider = FutureProvider.autoDispose.family<SignalSummary, int>((ref, id) => api.signal(id));
final sessionsProvider = FutureProvider.autoDispose<SessionsOverview>((ref) => api.sessions());
