import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'features/auth/auth.dart';
import 'features/auth/auth_screens.dart';
import 'features/home/home_screen.dart';
import 'notifications/notifications.dart';
import 'widgets/common.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await initLocalNotifications();
  runApp(const ProviderScope(child: GoldNewsApp()));
}

class GoldNewsApp extends ConsumerWidget {
  const GoldNewsApp({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final auth = ref.watch(authProvider);
    return MaterialApp(
      title: 'Gold News AI',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        brightness: Brightness.dark,
        colorScheme: ColorScheme.fromSeed(seedColor: gold, brightness: Brightness.dark, primary: gold),
        scaffoldBackgroundColor: const Color(0xFF0F1115),
        cardTheme: CardThemeData(color: const Color(0xFF181B22), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12))),
        inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
      ),
      home: auth.when(
        data: (me) => me == null ? const LoginScreen() : (me.canSeeSignals ? const Shell() : StatusScreen(me)),
        loading: () => const Scaffold(body: Center(child: CircularProgressIndicator())),
        error: (e, _) => Scaffold(
          body: ErrorRetry(e, () => ref.invalidate(authProvider)),
        ),
      ),
    );
  }
}
