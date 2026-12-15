import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api.dart';
import '../../core/models.dart';
import '../../core/storage.dart';
import '../../widgets/common.dart';
import 'auth.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});
  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _email = TextEditingController();
  final _pw = TextEditingController();
  String? _error;
  bool _busy = false;

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref.read(authProvider.notifier).login(_email.text.trim(), _pw.text);
    } catch (e) {
      setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _server() async {
    final c = TextEditingController(text: await Store.server());
    if (!mounted) return;
    final v = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Server address'),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          TextField(controller: c, decoration: const InputDecoration(hintText: 'https://…'), keyboardType: TextInputType.url, autocorrect: false),
          const SizedBox(height: 8),
          const Text('Only the address, for example https://name.ngrok-free.dev (no /admin at the end).',
              style: TextStyle(color: neutralColor, fontSize: 12)),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, c.text.trim()), child: const Text('Save')),
        ],
      ),
    );
    if (v != null && v.isNotEmpty) {
      // People often paste the admin page address; the app needs the bare server address.
      final clean = v.replaceAll(RegExp(r'/+$'), '').replaceAll(RegExp(r'/(admin|api)(/.*)?$'), '');
      await Store.setServer(clean);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: ListView(padding: const EdgeInsets.all(28), children: [
            const SizedBox(height: 24),
            Center(
              child: ClipRRect(
                borderRadius: BorderRadius.circular(28),
                child: Image.asset('assets/logo/kancyai_logo.png', width: 150, height: 150),
              ),
            ),
            const SizedBox(height: 14),
            const Text('GOLD NEWS AI', textAlign: TextAlign.center,
                style: TextStyle(color: gold, fontSize: 26, fontWeight: FontWeight.w800, letterSpacing: 1.5)),
            const SizedBox(height: 6),
            const Text('Gold research for NFP, CPI, PPI and FOMC', textAlign: TextAlign.center, style: TextStyle(color: neutralColor)),
            const SizedBox(height: 40),
            TextField(controller: _email, decoration: const InputDecoration(labelText: 'Email'), keyboardType: TextInputType.emailAddress, autofillHints: const [AutofillHints.email]),
            const SizedBox(height: 12),
            PasswordField(_pw, onSubmitted: (_) => _submit(), autofillHints: const [AutofillHints.password]),
            const SizedBox(height: 20),
            FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Signing in…' : 'Sign in')),
            if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: sellColor))),
            const SizedBox(height: 12),
            TextButton(
                onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const RegisterScreen())),
                child: const Text('Create an account')),
            TextButton(onPressed: _server, child: const Text('Server', style: TextStyle(color: neutralColor))),
          ]),
        ),
      );
}

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({super.key});
  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _pw = TextEditingController();
  String? _msg, _error;
  bool _busy = false;

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final m = await api.register(_email.text.trim(), _name.text.trim(), _pw.text);
      setState(() => _msg = m);
    } catch (e) {
      setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('Create account')),
        body: ListView(padding: const EdgeInsets.all(24), children: [
          if (_msg != null) ...[
            const Icon(Icons.hourglass_top, color: gold, size: 48),
            const SizedBox(height: 12),
            Text(_msg!, textAlign: TextAlign.center, style: const TextStyle(fontSize: 16)),
            const SizedBox(height: 8),
            const Text('Sign in after you are approved.', textAlign: TextAlign.center, style: TextStyle(color: neutralColor)),
            const SizedBox(height: 20),
            FilledButton(onPressed: () => Navigator.pop(context), child: const Text('Back to sign in')),
          ] else ...[
            TextField(controller: _name, decoration: const InputDecoration(labelText: 'Name')),
            const SizedBox(height: 12),
            TextField(controller: _email, decoration: const InputDecoration(labelText: 'Email'), keyboardType: TextInputType.emailAddress),
            const SizedBox(height: 12),
            PasswordField(_pw, helper: 'At least 10 characters, not only numbers', autofillHints: const [AutofillHints.newPassword]),
            const SizedBox(height: 20),
            FilledButton(onPressed: _busy ? null : _submit, child: const Text('Submit registration')),
            if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: sellColor))),
          ],
        ]),
      );
}

/// What PENDING, REJECTED and SUSPENDED users see: their status, nothing else.
class StatusScreen extends ConsumerWidget {
  final Me me;
  const StatusScreen(this.me, {super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final (icon, title, text) = switch (me.status) {
      'PENDING' => (Icons.hourglass_top, 'Waiting for approval', 'An administrator will review your registration. Check back later.'),
      'REJECTED' => (Icons.block, 'Registration not approved', 'Contact the administrator if you think this is a mistake.'),
      _ => (Icons.pause_circle, 'Account suspended', 'Your access to signals is paused. Contact the administrator.'),
    };
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(28),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Icon(icon, color: gold, size: 56),
              const SizedBox(height: 16),
              Text(title, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
              const SizedBox(height: 8),
              Text(text, textAlign: TextAlign.center, style: const TextStyle(color: neutralColor)),
              const SizedBox(height: 8),
              Text(me.email, style: const TextStyle(color: neutralColor)),
              const SizedBox(height: 24),
              FilledButton(onPressed: () => ref.read(authProvider.notifier).refreshMe(), child: const Text('Check status')),
              TextButton(onPressed: () => ref.read(authProvider.notifier).logout(), child: const Text('Sign out')),
            ]),
          ),
        ),
      ),
    );
  }
}
