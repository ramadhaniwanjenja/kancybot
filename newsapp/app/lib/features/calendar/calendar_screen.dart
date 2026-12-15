import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/providers.dart';
import '../../widgets/common.dart';
import '../signal/signal_screen.dart';

class CalendarScreen extends ConsumerWidget {
  const CalendarScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final events = ref.watch(eventsProvider);
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(eventsProvider),
      child: events.when(
        data: (list) => ListView(padding: const EdgeInsets.all(16), children: [
          const Text('News calendar', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
          const Text('NFP · CPI · PPI · FOMC, in your local time', style: TextStyle(color: neutralColor)),
          const SizedBox(height: 12),
          for (final e in list)
            Card(
              child: ListTile(
                onTap: e.signalId == null ? null : () => Navigator.push(context, MaterialPageRoute(builder: (_) => SignalScreen(e.signalId!))),
                title: Text(e.title, style: const TextStyle(fontWeight: FontWeight.w600)),
                subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(fmtLocal(e.release)),
                  const SizedBox(height: 6),
                  StatusChip(e.signalStatus),
                ]),
                trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                  Countdown(e.release, style: const TextStyle(fontWeight: FontWeight.w700)),
                  if (e.decision != null)
                    Text(e.decision == 'NO_TRADE' ? 'NO TRADE' : e.decision!, style: TextStyle(color: decisionColor(e.decision!), fontWeight: FontWeight.w800)),
                ]),
                isThreeLine: true,
              ),
            ),
        ]),
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(e, () => ref.invalidate(eventsProvider)),
      ),
    );
  }
}
