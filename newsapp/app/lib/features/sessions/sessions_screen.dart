import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../core/storage.dart';
import '../../widgets/common.dart';

/// London / New York ICC signals for gold, silver, Nasdaq, oil and Bitcoin (15-minute entries).
class SessionsScreen extends ConsumerStatefulWidget {
  const SessionsScreen({super.key});
  @override
  ConsumerState<SessionsScreen> createState() => _SessionsScreenState();
}

class _SessionsScreenState extends ConsumerState<SessionsScreen> {
  Timer? _t;
  bool _alerts = true;

  @override
  void initState() {
    super.initState();
    // While the screen is open, refresh every minute (one small request).
    _t = Timer.periodic(const Duration(minutes: 1), (_) => ref.invalidate(sessionsProvider));
    Store.sessionAlerts().then((v) => mounted ? setState(() => _alerts = v) : null);
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final data = ref.watch(sessionsProvider);
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(sessionsProvider),
      child: ListView(padding: const EdgeInsets.all(20), children: [
        const Text('SESSION SIGNALS', style: TextStyle(color: gold, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: 1.2)),
        const SizedBox(height: 4),
        const Text('ICC: 1H analysis, 15-minute entry, short term (8 hours max).', style: TextStyle(color: neutralColor)),
        const SizedBox(height: 16),
        data.when(
          data: (o) => _Body(o, alerts: _alerts, onAlerts: (v) async {
            await Store.setSessionAlerts(v);
            setState(() => _alerts = v);
          }),
          loading: () => const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator())),
          error: (e, _) => ErrorRetry(e, () => ref.invalidate(sessionsProvider)),
        ),
      ]),
    );
  }
}

class _Body extends StatelessWidget {
  final SessionsOverview o;
  final bool alerts;
  final ValueChanged<bool> onAlerts;
  const _Body(this.o, {required this.alerts, required this.onAlerts});

  @override
  Widget build(BuildContext context) {
    final hm = DateFormat('HH:mm');
    Widget win(String code, String name) {
      final w = o.windows[code];
      if (w == null) return const SizedBox();
      final txt = w.open ? 'OPEN until ${hm.format(w.end)}' : 'opens ${DateFormat('EEE HH:mm').format(w.start)}';
      return Expanded(
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: (w.open ? buyColor : neutralColor).withValues(alpha: .5)),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, style: const TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 2),
            Text(txt, style: TextStyle(color: w.open ? buyColor : neutralColor, fontSize: 13)),
          ]),
        ),
      );
    }

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [win('LON', 'London'), const SizedBox(width: 10), win('NY', 'New York')]),
      const SizedBox(height: 4),
      Text('Times are on your phone\'s clock.${o.scannedAt != null ? ' Updated ${hm.format(o.scannedAt!)}.' : ''}',
          style: const TextStyle(color: neutralColor, fontSize: 12)),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: const Text('Notify me of session signals'),
        subtitle: const Text('Checked every 15 min during the windows'),
        value: alerts,
        onChanged: onAlerts,
      ),
      for (final m in o.markets) _MarketCard(m, verdict: o.verdict[m.code] as String?),
      const SizedBox(height: 16),
      const Text('RECENT SIGNALS', style: TextStyle(color: neutralColor, fontSize: 12, letterSpacing: 1.2, fontWeight: FontWeight.w700)),
      const SizedBox(height: 8),
      if (o.recent.isEmpty) const Text('None yet.'),
      for (final t in o.recent.take(15)) _RecentRow(t),
      const SizedBox(height: 16),
      Text('Rule: ${o.rule}.', style: const TextStyle(color: neutralColor, fontSize: 12)),
      const SizedBox(height: 6),
      const Text(
          'Measured on past data, not proven: London did better than New York for gold and Bitcoin; New York gold was flat. '
          'Analysis only. You decide, you place the trade, you carry the risk.',
          style: TextStyle(color: neutralColor, fontSize: 12)),
    ]);
  }
}

String _p(double v) => v >= 1000 ? v.toStringAsFixed(1) : v >= 100 ? v.toStringAsFixed(2) : v.toStringAsFixed(3);

class _MarketCard extends StatelessWidget {
  final MarketState m;
  final String? verdict;
  const _MarketCard(this.m, {this.verdict});

  @override
  Widget build(BuildContext context) {
    final t = m.trade;
    final dec = t?.direction ?? 'NO TRADE';
    final c = decisionColor(t?.direction ?? '');
    String stat(String name, SessionStat? s) =>
        s == null ? '$name: not measured' : '$name ${s.avgR >= 0 ? '+' : ''}${s.avgR.toStringAsFixed(2)}R · ${(s.win * 100).round()}% won (${s.n})';
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text(m.name, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700))),
            if (m.price != null) Text(_p(m.price!), style: const TextStyle(color: neutralColor)),
            const SizedBox(width: 10),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(color: c.withValues(alpha: .15), borderRadius: BorderRadius.circular(20)),
              child: Text(dec, style: TextStyle(color: c, fontWeight: FontWeight.w800)),
            ),
          ]),
          const SizedBox(height: 8),
          if (t != null) ...[
            _Line('Entry', '${_p(t.entry)}${t.estimate ? ' (estimate)' : ''}', c),
            _Line('Stop loss', '${_p(t.sl)}   (${_p(t.slDistance)} away)', sellColor),
            _Line('Take profit', '${_p(t.tp)}   (${_p(t.tpDistance)} away · 1:${t.rPlanned.toStringAsFixed(1)})', buyColor),
            _Line('Close by', '${DateFormat('HH:mm').format(t.closeBy)} if SL/TP not hit', neutralColor),
            Text('${t.sessionName} session · signal ${DateFormat('HH:mm').format(t.signalTime)}',
                style: const TextStyle(color: neutralColor, fontSize: 12)),
            const SizedBox(height: 4),
            const Text('Late? If price has already moved more than half the stop distance from the entry, skip it.',
                style: TextStyle(fontSize: 12)),
          ] else
            Text(m.text),
          if (m.structure.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text('Structure  1H: ${(m.structure['1H'] ?? []).join(' ')}   ·   15m: ${(m.structure['15m'] ?? []).join(' ')}',
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
          ],
          const SizedBox(height: 8),
          Text('${stat('London', m.london)}\n${stat('New York', m.newYork)}${verdict != null ? '  ·  $verdict' : ''}',
              style: const TextStyle(color: neutralColor, fontSize: 12)),
          Text(m.delayedMin > 0 ? '${m.note}. Data ${m.delayedMin} min late.' : m.note,
              style: const TextStyle(color: neutralColor, fontSize: 11)),
        ]),
      ),
    );
  }
}

class _Line extends StatelessWidget {
  final String k, v;
  final Color c;
  const _Line(this.k, this.v, this.c);
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 4),
        child: Row(children: [
          SizedBox(width: 96, child: Text(k, style: const TextStyle(color: neutralColor))),
          Expanded(child: Text(v, style: TextStyle(color: c, fontWeight: FontWeight.w600))),
        ]),
      );
}

class _RecentRow extends StatelessWidget {
  final SessionTrade t;
  const _RecentRow(this.t);
  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (t.status) {
      'WIN' => ('TP hit', buyColor),
      'LOSS' => ('SL hit', sellColor),
      'TIME' => ('closed at 8h', neutralColor),
      _ => ('open', gold),
    };
    final r = t.resultR == null ? '' : '  ${t.resultR! >= 0 ? '+' : ''}${t.resultR!.toStringAsFixed(1)}R';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(children: [
        SizedBox(width: 74, child: Text(t.market, style: const TextStyle(fontWeight: FontWeight.w600))),
        SizedBox(width: 44, child: Text(t.direction, style: TextStyle(color: decisionColor(t.direction)))),
        Expanded(child: Text('${DateFormat('d MMM HH:mm').format(t.signalTime)} ${t.session}', style: const TextStyle(fontSize: 13))),
        Text('$label$r', style: TextStyle(color: color, fontSize: 13)),
      ]),
    );
  }
}
