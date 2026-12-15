import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api.dart';
import '../../core/models.dart';
import '../../widgets/common.dart';

final _usersProvider = FutureProvider.autoDispose.family<List<AdminUser>, String?>((ref, status) => api.adminUsers(status: status));
final _statusProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) => api.adminStatus());
final _settingsProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) => api.adminSettings());

String _pct(dynamic v) => v == null ? '—' : '${((v as num) * 100).round()}%';

/// Admin tools on the phone: approve people, change settings, check the system.
/// Shown only to admin accounts; the server checks the role on every request too.
class AdminScreen extends StatelessWidget {
  const AdminScreen({super.key});
  @override
  Widget build(BuildContext context) => const DefaultTabController(
        length: 3,
        child: Column(children: [
          TabBar(tabs: [Tab(text: 'Users'), Tab(text: 'Settings'), Tab(text: 'System')]),
          Expanded(child: TabBarView(children: [_Users(), _Settings(), _System()])),
        ]),
      );
}

// ------------------------------------------------------------------ users

class _Users extends ConsumerStatefulWidget {
  const _Users();
  @override
  ConsumerState<_Users> createState() => _UsersState();
}

class _UsersState extends ConsumerState<_Users> {
  String? _filter = 'PENDING';
  static const _filters = {'PENDING': 'Waiting', 'APPROVED': 'Approved', 'SUSPENDED': 'Suspended', null: 'All'};

  Future<void> _act(AdminUser u, String action) async {
    if (action == 'delete' || action == 'reset-access' || action == 'deactivate') {
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('${_actionLabel(action)}?'),
          content: Text(switch (action) {
            'delete' => 'Delete ${u.email} for good? This cannot be undone.',
            'reset-access' => 'Sign ${u.email} out everywhere and make a one-time password for them?',
            _ => 'Deactivate ${u.email}? They will be signed out.',
          }),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(_actionLabel(action))),
          ],
        ),
      );
      if (ok != true) return;
    }
    try {
      final temp = await api.adminUserAction(u.id, action);
      if (!mounted) return;
      ref.invalidate(_usersProvider);
      if (temp != null) {
        await showDialog(
          context: context,
          builder: (ctx) => AlertDialog(
            title: const Text('Temporary password'),
            content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              SelectableText(temp, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
              const SizedBox(height: 8),
              Text('Send it to ${u.email} privately. They should change it in Account after signing in.',
                  style: const TextStyle(color: neutralColor)),
            ]),
            actions: [
              TextButton(onPressed: () => Clipboard.setData(ClipboardData(text: temp)), child: const Text('Copy')),
              FilledButton(onPressed: () => Navigator.pop(ctx), child: const Text('Done')),
            ],
          ),
        );
      } else {
        _toast('${u.email}: ${_actionLabel(action).toLowerCase()} done');
      }
    } on ApiException catch (e) {
      _toast(e.message);
    }
  }

  void _toast(String m) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(m)));

  @override
  Widget build(BuildContext context) {
    final users = ref.watch(_usersProvider(_filter));
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(_usersProvider),
      child: ListView(padding: const EdgeInsets.all(12), children: [
        Wrap(spacing: 8, children: [
          for (final f in _filters.entries)
            ChoiceChip(label: Text(f.value), selected: _filter == f.key, onSelected: (_) => setState(() => _filter = f.key)),
        ]),
        const SizedBox(height: 8),
        users.when(
          data: (list) => list.isEmpty
              ? Padding(
                  padding: const EdgeInsets.all(24),
                  child: Text(_filter == 'PENDING' ? 'Nobody is waiting for approval.' : 'No users here.',
                      textAlign: TextAlign.center, style: const TextStyle(color: neutralColor)))
              : Column(children: [for (final u in list) _UserCard(u, (a) => _act(u, a))]),
          loading: () => const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
          error: (e, _) => ErrorRetry(e, () => ref.invalidate(_usersProvider)),
        ),
      ]),
    );
  }
}

String _actionLabel(String a) => switch (a) {
      'approve' => 'Approve',
      'reject' => 'Reject',
      'suspend' => 'Suspend',
      'reactivate' => 'Reactivate',
      'deactivate' => 'Deactivate',
      'reset-access' => 'Reset password',
      'delete' => 'Delete',
      _ => a,
    };

class _UserCard extends StatelessWidget {
  final AdminUser u;
  final ValueChanged<String> onAction;
  const _UserCard(this.u, this.onAction);

  List<String> get _main => switch (u.status) {
        'PENDING' => ['approve', 'reject'],
        'APPROVED' => ['suspend'],
        'SUSPENDED' || 'DEACTIVATED' => ['reactivate'],
        'REJECTED' => ['approve'],
        _ => [],
      };

  @override
  Widget build(BuildContext context) {
    final color = switch (u.status) { 'APPROVED' => buyColor, 'PENDING' => gold, _ => sellColor };
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 12, 4, 8),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(u.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                Text(u.email, style: const TextStyle(color: neutralColor)),
              ]),
            ),
            Text(u.role == 'ADMIN' ? 'ADMIN' : u.status, style: TextStyle(color: u.role == 'ADMIN' ? gold : color, fontSize: 12)),
            if (u.role != 'ADMIN')
              PopupMenuButton<String>(
                onSelected: onAction,
                itemBuilder: (_) => [
                  for (final a in ['deactivate', 'reset-access', 'delete'])
                    PopupMenuItem(value: a, child: Text(_actionLabel(a))),
                ],
              ),
          ]),
          Text(
            'Registered ${u.createdAt != null ? fmtDate(u.createdAt!) : '—'}'
            '${u.lastLoginAt != null ? ' · last sign-in ${fmtLocal(u.lastLoginAt!)}' : ''}',
            style: const TextStyle(color: neutralColor, fontSize: 12),
          ),
          if (u.role != 'ADMIN' && _main.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8, right: 10),
              child: Row(children: [
                for (final a in _main)
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: a == 'approve' || a == 'reactivate'
                        ? FilledButton(onPressed: () => onAction(a), child: Text(_actionLabel(a)))
                        : OutlinedButton(onPressed: () => onAction(a), child: Text(_actionLabel(a))),
                  ),
              ]),
            ),
        ]),
      ),
    );
  }
}

// ------------------------------------------------------------------ settings

class _Settings extends ConsumerWidget {
  const _Settings();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final s = ref.watch(_settingsProvider);
    Future<void> put(String k, bool v) async {
      try {
        await api.adminSaveSettings({k: v});
        ref.invalidate(_settingsProvider);
      } on ApiException catch (e) {
        if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }

    return s.when(
      data: (s) => ListView(padding: const EdgeInsets.all(12), children: [
        Card(
          child: Column(children: [
            SwitchListTile(
              title: const Text('Publish signals automatically'),
              subtitle: const Text('Off: each signal waits for you to publish it in the web admin (Signals tab).'),
              value: s['auto_publish'] == true,
              onChanged: (v) => put('auto_publish', v),
            ),
            SwitchListTile(
              title: const Text('Notify when research starts'),
              subtitle: const Text('6 hours before each release.'),
              value: s['notify_research_started'] == true,
              onChanged: (v) => put('notify_research_started', v),
            ),
            SwitchListTile(
              title: const Text('Notify when a signal is ready'),
              value: s['notify_new_signal'] == true,
              onChanged: (v) => put('notify_new_signal', v),
            ),
            SwitchListTile(
              title: const Text('Session signals (London / New York)'),
              subtitle: const Text('Scan gold, silver, Nasdaq, oil and Bitcoin every 5 minutes around the windows.'),
              value: s['sessions_enabled'] == true,
              onChanged: (v) => put('sessions_enabled', v),
            ),
            SwitchListTile(
              title: const Text('Push session signals'),
              subtitle: const Text('Firebase push only; phones also check by themselves every 15 minutes.'),
              value: s['notify_session_signal'] == true,
              onChanged: (v) => put('notify_session_signal', v),
            ),
          ]),
        ),
        const Padding(
          padding: EdgeInsets.all(8),
          child: Text('Changes apply immediately and are recorded in the audit log. More tools (signal review, logs, '
              'calendar edits) are in the web admin: your server address + /admin.',
              style: TextStyle(color: neutralColor, fontSize: 12)),
        ),
      ]),
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (e, _) => ErrorRetry(e, () => ref.invalidate(_settingsProvider)),
    );
  }
}

// ------------------------------------------------------------------ system

class _System extends ConsumerWidget {
  const _System();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final st = ref.watch(_statusProvider);
    return RefreshIndicator(
      onRefresh: () async => ref.invalidate(_statusProvider),
      child: st.when(
        data: (s) {
          final users = (s['users'] as Map?) ?? {};
          final next = s['next_event'] as Map?;
          final v = (s['validation'] as Map?) ?? {};
          final rule = v['rule'] as Map?;
          final t1 = v['trader_1h'] as Map?;
          return ListView(padding: const EdgeInsets.all(12), children: [
            _Card('Users', [
              'Waiting for approval: ${users['PENDING'] ?? 0}',
              'Approved: ${users['APPROVED'] ?? 0} · Suspended: ${users['SUSPENDED'] ?? 0} · Rejected: ${users['REJECTED'] ?? 0}',
            ]),
            _Card('Engine', [
              'Next event: ${next == null ? '—' : '${next['key']} at ${fmtLocal(DateTime.parse(next['release_utc']).toLocal())}'}',
              'Last research run: ${s['last_successful_run'] == null ? '—' : fmtLocal(DateTime.parse(s['last_successful_run']).toLocal())}',
              'Errors in the last 24 h: ${s['errors_24h'] ?? 0}',
              'Phone alerts: ${s['push_mode'] == 'fcm' ? 'Firebase push' : 'phones check every hour'}',
            ]),
            if (rule != null)
              _Card('Signal track record', [
                'All release days since 2010: right ${_pct(rule['hit_rate'])} of ${rule['n']}.',
                'Since 2018: ${_pct(v['rule_since_2018'])}.',
                if (t1 != null) 'At entry just before the news, 1 hour later: ${_pct(t1['hit_rate'])} of ${t1['n']} (close to a coin flip).',
              ]),
            if (next != null)
              Padding(
                padding: const EdgeInsets.all(8),
                child: OutlinedButton.icon(
                  icon: const Icon(Icons.play_arrow),
                  label: Text('Run research now for ${next['key']}'),
                  onPressed: () async {
                    try {
                      await api.adminRunResearch(next['key']);
                      if (context.mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
                            content: Text('Started. Takes about a minute. The result is held for you in the web admin Signals tab; users are not notified.')));
                      }
                    } on ApiException catch (e) {
                      if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
                    }
                  },
                ),
              ),
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 8),
              child: Text('A manual run is for checking only: the scheduled run 6 hours before the release still happens.',
                  style: TextStyle(color: neutralColor, fontSize: 12)),
            ),
          ]);
        },
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => ErrorRetry(e, () => ref.invalidate(_statusProvider)),
      ),
    );
  }
}

class _Card extends StatelessWidget {
  final String title;
  final List<String> lines;
  const _Card(this.title, this.lines);
  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: const TextStyle(color: gold, fontWeight: FontWeight.w700)),
            const SizedBox(height: 6),
            for (final l in lines) Padding(padding: const EdgeInsets.only(bottom: 3), child: Text(l)),
          ]),
        ),
      );
}
