import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api.dart';
import '../../core/config.dart';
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
      Card(
        child: ListTile(
          leading: const CircleAvatar(radius: 24, backgroundImage: AssetImage('assets/logo/kancyai_logo_round.png')),
          title: Text(me.name),
          subtitle: Text(me.email),
          trailing: Text(me.isAdmin ? 'ADMIN' : me.status, style: const TextStyle(color: gold)),
        ),
      ),
      Card(
        child: SwitchListTile(
          title: const Text('Signal notifications'),
          subtitle: const Text('Alerts when research starts and when a signal is ready'),
          value: me.notificationsEnabled,
          onChanged: (v) => ref.read(authProvider.notifier).setNotifications(v),
        ),
      ),
      Card(
        child: ListTile(
          leading: const Icon(Icons.lock_outline),
          title: const Text('Change password'),
          onTap: () => showDialog(context: context, builder: (_) => const _ChangePassword()),
        ),
      ),
      const Card(
        child: Padding(
          padding: EdgeInsets.all(14),
          child: Text(
            'KancyAI gives research estimates, not financial advice. It never places trades. '
            'Each signal is BUY or SELL 6 hours before the news. The % is how often that call was right on past '
            'releases, so a low % means be careful. Always use a stop.',
            style: TextStyle(color: neutralColor),
          ),
        ),
      ),
      const SizedBox(height: 12),
      OutlinedButton(onPressed: () => ref.read(authProvider.notifier).logout(), child: const Text('Sign out')),
      const SizedBox(height: 12),
      const Center(child: Text('KancyAI version $appVersion', style: TextStyle(color: neutralColor, fontSize: 12))),
    ]);
  }
}

class _ChangePassword extends StatefulWidget {
  const _ChangePassword();
  @override
  State<_ChangePassword> createState() => _ChangePasswordState();
}

class _ChangePasswordState extends State<_ChangePassword> {
  final _cur = TextEditingController();
  final _new = TextEditingController();
  String? _error;
  bool _busy = false;

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await api.changePassword(_cur.text, _new.text);
      if (!mounted) return;
      Navigator.pop(context);
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Password changed. Other devices are signed out.')));
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Change password'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          PasswordField(_cur, label: 'Current password', autofillHints: const [AutofillHints.password]),
          const SizedBox(height: 10),
          PasswordField(_new, label: 'New password', helper: 'At least 10 characters, not only numbers',
              autofillHints: const [AutofillHints.newPassword]),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 10), child: Text(_error!, style: const TextStyle(color: sellColor))),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: _busy ? null : _save, child: Text(_busy ? 'Saving…' : 'Save')),
        ],
      );
}
