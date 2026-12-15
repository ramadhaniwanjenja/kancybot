import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/models.dart';
import '../../core/providers.dart';
import '../../widgets/common.dart';
import '../account/account_screen.dart';
import '../admin/admin_screen.dart';
import '../auth/auth.dart';
import '../calendar/calendar_screen.dart';
import '../history/history_screen.dart';
import '../sessions/sessions_screen.dart';
import '../signal/signal_screen.dart';

/// The selected bottom tab. Home's "Session signals" card uses it to jump to the Sessions tab.
final shellTab = ValueNotifier<int>(0);

class Shell extends ConsumerStatefulWidget {
  const Shell({super.key});
  @override
  ConsumerState<Shell> createState() => _ShellState();
}

class _ShellState extends ConsumerState<Shell> {
  int get _i => shellTab.value;

  @override
  void initState() {
    super.initState();
    shellTab.addListener(_changed);
  }

  @override
  void dispose() {
    shellTab.removeListener(_changed);
    super.dispose();
  }

  void _changed() => setState(() {});

  @override
  Widget build(BuildContext context) {
    final admin = ref.watch(authProvider).value?.isAdmin ?? false;
    final pages = [const HomeScreen(), const SessionsScreen(), const CalendarScreen(), const HistoryScreen(), if (admin) const AdminScreen(), const AccountScreen()];
    final i = _i.clamp(0, pages.length - 1);
    return Scaffold(
      body: SafeArea(child: pages[i]),
      bottomNavigationBar: NavigationBar(
        selectedIndex: i,
        onDestinationSelected: (n) => shellTab.value = n,
        destinations: [
          const NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Home'),
          const NavigationDestination(icon: Icon(Icons.candlestick_chart_outlined), label: 'Sessions'),
          const NavigationDestination(icon: Icon(Icons.event_outlined), label: 'Calendar'),
          const NavigationDestination(icon: Icon(Icons.history), label: 'History'),
          if (admin) const NavigationDestination(icon: Icon(Icons.admin_panel_settings_outlined), label: 'Admin'),
          const NavigationDestination(icon: Icon(Icons.person_outline), label: 'Account'),
        ],
      ),
    );
  }
}

class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final events = ref.watch(eventsProvider);
    final latest = ref.watch(latestProvider);
    return RefreshIndicator(
      onRefresh: () async {
        ref.invalidate(eventsProvider);
        ref.invalidate(latestProvider);
      },
      child: ListView(padding: const EdgeInsets.all(20), children: [
        Row(children: [
          ClipRRect(borderRadius: BorderRadius.circular(10), child: Image.asset('assets/logo/kancyai_logo.png', width: 40, height: 40)),
          const SizedBox(width: 12),
          const Text('KANCYAI', style: TextStyle(color: gold, fontSize: 22, fontWeight: FontWeight.w800, letterSpacing: 1.2)),
        ]),
        const SizedBox(height: 16),
        Card(
          child: ListTile(
            leading: const Icon(Icons.candlestick_chart_outlined, color: gold),
            title: const Text('Session signals', style: TextStyle(fontWeight: FontWeight.w700)),
            subtitle: const Text('Gold, Silver, Nasdaq, Oil, Bitcoin - London & New York, 15-minute entries'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => shellTab.value = 1,
          ),
        ),
        const SizedBox(height: 20),
        const _Label('UPCOMING NEWS'),
        events.when(
          data: (list) {
            final next = list.where((e) => e.release.isAfter(DateTime.now())).toList();
            return next.isEmpty ? const Text('No scheduled events.') : _UpcomingCard(next.first);
          },
          loading: () => const _Loading(),
          error: (e, _) => ErrorRetry(e, () => ref.invalidate(eventsProvider)),
        ),
        const SizedBox(height: 24),
        const _Label('LATEST SIGNAL'),
        latest.when(
          data: (s) => s == null ? const Text('No signals yet.') : _SignalCard(s),
          loading: () => const _Loading(),
          error: (e, _) => ErrorRetry(e, () => ref.invalidate(latestProvider)),
        ),
      ]),
    );
  }
}

class _Label extends StatelessWidget {
  final String t;
  const _Label(this.t);
  @override
  Widget build(BuildContext context) =>
      Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(t, style: const TextStyle(color: neutralColor, fontSize: 12, letterSpacing: 1.2)));
}

class _Loading extends StatelessWidget {
  const _Loading();
  @override
  Widget build(BuildContext context) => const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()));
}

class _UpcomingCard extends StatelessWidget {
  final EventItem e;
  const _UpcomingCard(this.e);
  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(e.title, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(fmtLocal(e.release), style: const TextStyle(color: neutralColor)),
            const SizedBox(height: 12),
            Countdown(e.release, style: const TextStyle(fontSize: 34, fontWeight: FontWeight.w800, fontFeatures: [FontFeature.tabularFigures()])),
            const SizedBox(height: 10),
            Row(children: [
              StatusChip(e.signalStatus),
              const SizedBox(width: 8),
              if (e.signalStatus == 'SCHEDULED') Text('at ${fmtLocal(e.analysis)}', style: const TextStyle(color: neutralColor, fontSize: 12)),
            ]),
          ]),
        ),
      );
}

class _SignalCard extends StatelessWidget {
  final SignalSummary s;
  const _SignalCard(this.s);
  @override
  Widget build(BuildContext context) {
    final c = decisionColor(s.decision);
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => SignalScreen(s.id))),
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(s.decisionLabel, style: TextStyle(color: c, fontSize: 36, fontWeight: FontWeight.w900)),
            Text(s.confidenceLabel.toUpperCase(),
                style: TextStyle(color: s.confidence == null ? neutralColor : c, fontWeight: FontWeight.w700, letterSpacing: 1)),
            if (s.moveLabel != null)
              Padding(padding: const EdgeInsets.only(top: 4), child: Text(s.moveLabel!, style: const TextStyle(color: gold))),
            const SizedBox(height: 10),
            Text('${s.eventType}: ${s.generatedAt != null ? fmtLocal(s.generatedAt!) : ''}',
                style: const TextStyle(color: neutralColor)),
            const SizedBox(height: 10),
            Text(s.summary ?? s.headline ?? '', maxLines: 4, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 14),
            const Align(alignment: Alignment.centerRight, child: Text('VIEW FULL ANALYSIS  →', style: TextStyle(color: gold, fontWeight: FontWeight.w700))),
          ]),
        ),
      ),
    );
  }
}
