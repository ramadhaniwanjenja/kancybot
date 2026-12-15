import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../widgets/common.dart';
import '../signal/signal_screen.dart';

class HistoryScreen extends ConsumerWidget {
  const HistoryScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final hist = ref.watch(historyProvider);
    final perf = ref.watch(performanceProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(historyProvider);
        ref.invalidate(performanceProvider);
      },
      child: ListView(padding: const EdgeInsets.all(16), children: [
        const Text('Signal history', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        perf.maybeWhen(data: (p) => _PerfCard(p), orElse: () => const SizedBox()),
        hist.when(
          data: (list) => list.isEmpty
              ? const Padding(padding: EdgeInsets.all(24), child: Text('No signals yet.'))
              : Column(children: [for (final s in list) _Row(s)]),
          loading: () => const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          error: (e, _) => ErrorRetry(e, () => ref.invalidate(historyProvider)),
        ),
      ]),
    );
  }
}

class _PerfCard extends StatelessWidget {
  final Performance p;
  const _PerfCard(this.p);
  String _rate(int a, int n) => n == 0 ? '—' : '${(a * 100 / n).round()}% ($a/$n)';
  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(p.noTrade > 0 ? '${p.signals} signals (${p.noTrade} older NO TRADE)' : '${p.signals} signals'),
            Text('BUY/SELL calls correct: ${_rate(p.directionalCorrect, p.directionalCalls)}'),
            Text('Model research lean correct: ${_rate(p.shadowCorrect, p.shadowTracked)}', style: const TextStyle(color: neutralColor)),
          ]),
        ),
      );
}

class _Row extends StatelessWidget {
  final SignalSummary s;
  const _Row(this.s);
  @override
  Widget build(BuildContext context) {
    final o = s.outcome;
    String result;
    if (o == null || o.goldReturn == null) {
      result = 'Awaiting result';
    } else {
      final move = 'Gold ${o.goldReturn! >= 0 ? '+' : ''}${(o.goldReturn! * 100).toStringAsFixed(2)}%';
      result = o.decisionCorrect == null ? move : '$move · ${o.decisionCorrect! ? 'Correct' : 'Wrong'}';
    }
    return Card(
      child: ListTile(
        onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => SignalScreen(s.id))),
        title: Text('${s.eventType} · ${fmtDate(s.release)}'),
        subtitle: Text(result),
        trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text(s.decision == 'NO_TRADE' ? 'NO TRADE' : s.decision, style: TextStyle(color: decisionColor(s.decision), fontWeight: FontWeight.w800)),
          Text(s.confidence == null ? '—' : '${(s.confidence! * 100).round()}%', style: const TextStyle(color: neutralColor)),
        ]),
      ),
    );
  }
}
