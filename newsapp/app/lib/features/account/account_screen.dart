import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../widgets/common.dart';
import '../auth/auth.dart';

class AccountScreen extends ConsumerWidget {
  const AccountScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(authProvider).value;
    if (me == null) return const SizedBox();
    return ListView(padding: const EdgeInsets.all(16), children: [
      const Text('Account', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
      const SizedBox(height: 12),
      Card(child: ListTile(title: Text(me.name), subtitle: Text(me.email), trailing: Text(me.status, style: const TextStyle(color: gold)))),
      Card(
        child: SwitchListTile(
          title: const Text('Signal notifications'),
          subtitle: const Text('Alerts when research starts and when a signal is ready'),
          value: me.notificationsEnabled,
          onChanged: (v) => ref.read(authProvider.notifier).setNotifications(v),
        ),
      ),
      const Card(
        child: Padding(
          padding: EdgeInsets.all(14),
          child: Text(
            'Gold News AI gives research estimates, not financial advice. It never places trades. '
            'Signals are NO TRADE unless the model has passed testing on past releases.',
            style: TextStyle(color: neutralColor),
          ),
        ),
      ),
      const SizedBox(height: 12),
      OutlinedButton(onPressed: () => ref.read(authProvider.notifier).logout(), child: const Text('Sign out')),
    ]);
  }
}
