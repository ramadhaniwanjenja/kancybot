import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../widgets/common.dart';

class SignalScreen extends ConsumerWidget {
  final int id;
  const SignalScreen(this.id, {super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(signalProvider(id));
    return Scaffold(
      appBar: AppBar(title: const Text('Full analysis')),
      body: s.when(
        data: (s) => _Body(s),
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(e, () => ref.invalidate(signalProvider(id))),
      ),
    );
  }
}

class _Body extends StatelessWidget {
  final SignalSummary s;
  const _Body(this.s);

  List<String> _lines(dynamic v) => (v as List? ?? []).map((e) => '$e').toList();

  @override
  Widget build(BuildContext context) {
    final r = s.report ?? {};
    final c = decisionColor(s.decision);
    final ev = (r['event'] as Map?) ?? {};
    final sections = (r['sections'] as List? ?? []).cast<Map>();
    final scenarios = (r['scenarios'] as List? ?? []).cast<Map>();
    final sources = (r['sources'] as List? ?? []).cast<Map>();
    final lean = (r['research_lean'] as Map?) ?? {};
    final validation = (r['validation'] as Map?) ?? {};
    return ListView(padding: const EdgeInsets.all(20), children: [
      Text(s.eventTitle, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
      Text('Release ${fmtLocal(s.release)}${s.generatedAt != null ? ' · analysed ${fmtLocal(s.generatedAt!)}' : ''}',
          style: const TextStyle(color: neutralColor)),
      const SizedBox(height: 16),
      Text(s.decisionLabel, style: TextStyle(color: c, fontSize: 40, fontWeight: FontWeight.w900)),
      Text(s.confidenceLabel.toUpperCase(), style: TextStyle(color: s.confidence == null ? neutralColor : c, fontWeight: FontWeight.w700)),
      if (s.bias != null) Text('Bias: ${s.bias}', style: const TextStyle(color: neutralColor)),
      const SizedBox(height: 14),
      Text(s.summary ?? '', style: const TextStyle(fontSize: 15)),
      const SizedBox(height: 10),
      _Box('Expected scenario', [r['expected_scenario']?.toString() ?? '—']),
      for (final sec in sections) _Section(sec['title'] ?? '', _lines(sec['lines']), initiallyExpanded: sec['id'] == 'expectations'),
      _Section('Alternative scenarios', [for (final x in scenarios) '${x['name']}: ${x['condition']}. ${x['reaction']}']),
      _Section('Model research lean (not a signal)', [
        lean['p_up'] == null ? 'Model not available.' : 'Model probability that gold rises: ${((lean['p_up'] as num) * 100).round()}%.',
        '${lean['note'] ?? ''}',
        if (validation['n'] != null)
          'Tested on ${validation['n']} past ${ev['type']} releases: right ${((validation['accuracy'] ?? 0) * 100).round()}% of the time '
              '(always guessing the usual direction: ${((validation['base_accuracy'] ?? 0) * 100).round()}%).',
      ]),
      _Section('Data sources', [
        for (final x in sources)
          '${x['name']}: ${x['status']}${x['data_as_of'] != null ? ', data as of ${x['data_as_of']}' : ''}'
              '${(x['note'] ?? '').toString().isNotEmpty ? ' (${x['note']})' : ''}',
        for (final p in _lines(r['problems'])) 'Problem: $p',
      ]),
      if (s.outcome != null) _Box('What happened', [
        'Gold ${(s.outcome!.goldReturn ?? 0) >= 0 ? 'rose' : 'fell'} ${((s.outcome!.goldReturn ?? 0) * 100).abs().toStringAsFixed(2)}% '
            'from the analysis to 2 hours after the release.',
      ]),
      const SizedBox(height: 16),
      Text(r['disclaimer']?.toString() ?? 'This is a research estimate, not a guarantee or an instruction to trade.',
          style: const TextStyle(color: neutralColor, fontSize: 12)),
    ]);
  }
}

class _Box extends StatelessWidget {
  final String title;
  final List<String> lines;
  const _Box(this.title, this.lines);
  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: const TextStyle(color: gold, fontWeight: FontWeight.w700)),
            const SizedBox(height: 6),
            for (final l in lines) Text(l),
          ]),
        ),
      );
}

class _Section extends StatelessWidget {
  final String title;
  final List<String> lines;
  final bool initiallyExpanded;
  const _Section(this.title, this.lines, {this.initiallyExpanded = false});
  @override
  Widget build(BuildContext context) => Card(
        child: ExpansionTile(
          title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
          initiallyExpanded: initiallyExpanded,
          shape: const Border(),
          childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
          expandedCrossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (final l in lines)
              Padding(padding: const EdgeInsets.only(bottom: 6), child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('•  ', style: TextStyle(color: gold)),
                Expanded(child: Text(l)),
              ])),
          ],
        ),
      );
}
