import 'dart:async';

import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

const gold = Color(0xFFD4A64A);
const buyColor = Color(0xFF4CAF7A);
const sellColor = Color(0xFFE06666);
const neutralColor = Color(0xFF9AA0AA);

Color decisionColor(String d) => switch (d) { 'BUY' => buyColor, 'SELL' => sellColor, _ => neutralColor };

String fmtLocal(DateTime t) => DateFormat('EEE d MMM, HH:mm').format(t);
String fmtDate(DateTime t) => DateFormat('d MMM yyyy').format(t);

/// Live countdown to a release time, in the phone's own time zone.
class Countdown extends StatefulWidget {
  final DateTime to;
  final TextStyle? style;
  const Countdown(this.to, {super.key, this.style});
  @override
  State<Countdown> createState() => _CountdownState();
}

class _CountdownState extends State<Countdown> {
  late Timer _t;
  @override
  void initState() {
    super.initState();
    _t = Timer.periodic(const Duration(seconds: 1), (_) => setState(() {}));
  }

  @override
  void dispose() {
    _t.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.to.difference(DateTime.now());
    if (d.isNegative) return Text('Released', style: widget.style);
    final days = d.inDays, h = d.inHours % 24, m = d.inMinutes % 60, s = d.inSeconds % 60;
    final txt = days > 0 ? '${days}d ${h}h ${m}m' : '${h.toString().padLeft(2, '0')}:${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}';
    return Text(txt, style: widget.style);
  }
}

class ErrorRetry extends StatelessWidget {
  final Object error;
  final VoidCallback onRetry;
  const ErrorRetry(this.error, this.onRetry, {super.key});
  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text('$error', textAlign: TextAlign.center),
            const SizedBox(height: 12),
            OutlinedButton(onPressed: onRetry, child: const Text('Try again')),
          ]),
        ),
      );
}

class StatusChip extends StatelessWidget {
  final String status;
  const StatusChip(this.status, {super.key});
  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (status) {
      'PUBLISHED' => ('Signal ready', gold),
      'RESEARCHING' => ('AI research in progress', gold),
      'UNDER_REVIEW' => ('Under review', neutralColor),
      'FAILED' => ('No signal: research failed', sellColor),
      'RELEASED' => ('Released', neutralColor),
      _ => ('Signal 6h before release', neutralColor),
    };
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(border: Border.all(color: color.withValues(alpha: .6)), borderRadius: BorderRadius.circular(20)),
      child: Text(label, style: TextStyle(color: color, fontSize: 12)),
    );
  }
}

/// Password box with an eye button to show or hide what was typed.
class PasswordField extends StatefulWidget {
  final TextEditingController controller;
  final String label;
  final String? helper;
  final ValueChanged<String>? onSubmitted;
  final List<String>? autofillHints;
  const PasswordField(this.controller, {super.key, this.label = 'Password', this.helper, this.onSubmitted, this.autofillHints});
  @override
  State<PasswordField> createState() => _PasswordFieldState();
}

class _PasswordFieldState extends State<PasswordField> {
  bool _hidden = true;
  @override
  Widget build(BuildContext context) => TextField(
        controller: widget.controller,
        obscureText: _hidden,
        autocorrect: false,
        enableSuggestions: false,
        autofillHints: widget.autofillHints,
        onSubmitted: widget.onSubmitted,
        decoration: InputDecoration(
          labelText: widget.label,
          helperText: widget.helper,
          suffixIcon: IconButton(
            icon: Icon(_hidden ? Icons.visibility_outlined : Icons.visibility_off_outlined),
            tooltip: _hidden ? 'Show password' : 'Hide password',
            onPressed: () => setState(() => _hidden = !_hidden),
          ),
        ),
      );
}
