import 'dart:convert';

import 'package:http/http.dart' as http;

import 'models.dart';
import 'storage.dart';

class ApiException implements Exception {
  final int status;
  final String message;
  ApiException(this.status, this.message);
  @override
  String toString() => message;
}

/// Talks to the FastAPI backend over HTTPS. Release builds refuse plain HTTP.
class Api {
  Future<Uri> _uri(String path, [Map<String, String>? q]) async {
    final base = (await Store.server()).trim().replaceAll(RegExp(r'/+$'), '');
    if (base.isEmpty) throw ApiException(0, 'Set the server address first (Server, on the sign-in screen).');
    final uri = Uri.parse('$base/api$path').replace(queryParameters: q);
    const isRelease = bool.fromEnvironment('dart.vm.product');
    if (isRelease && uri.scheme != 'https') throw ApiException(0, 'The server address must start with https://');
    return uri;
  }

  Future<dynamic> _call(String method, String path, {Object? body, Map<String, String>? query}) async {
    final token = await Store.token();
    final headers = {'Content-Type': 'application/json', if (token != null) 'Authorization': 'Bearer $token'};
    final uri = await _uri(path, query);
    http.Response r;
    try {
      final req = switch (method) {
        'POST' => http.post(uri, headers: headers, body: jsonEncode(body ?? {})),
        'PATCH' => http.patch(uri, headers: headers, body: jsonEncode(body ?? {})),
        'PUT' => http.put(uri, headers: headers, body: jsonEncode(body ?? {})),
        _ => http.get(uri, headers: headers),
      };
      r = await req.timeout(const Duration(seconds: 25));
    } catch (_) {
      throw ApiException(0, 'Cannot reach the server. Check your internet connection.');
    }
    final data = r.body.isEmpty ? null : jsonDecode(utf8.decode(r.bodyBytes));
    if (r.statusCode >= 400) {
      final d = data is Map ? data['detail'] : null;
      // FastAPI field errors come as a list: show the first one in plain words.
      final msg = d is String
          ? d
          : (d is List && d.isNotEmpty && d.first is Map)
              ? '${(d.first as Map)['msg']}'.replaceFirst('String should have', 'Must have')
              : 'Request failed (${r.statusCode})';
      throw ApiException(r.statusCode, msg);
    }
    return data;
  }

  Future<Me> login(String email, String password) async {
    final j = await _call('POST', '/auth/login', body: {'email': email, 'password': password});
    await Store.setToken(j['token']);
    return Me.fromJson(j['user']);
  }

  Future<String> register(String email, String name, String password) async =>
      (await _call('POST', '/auth/register', body: {'email': email, 'name': name, 'password': password}))['message'];

  Future<Me> me() async => Me.fromJson(await _call('GET', '/me'));
  Future<Me> setNotifications(bool on) async =>
      Me.fromJson(await _call('PATCH', '/me/preferences', body: {'notifications_enabled': on}));
  Future<void> registerDevice(String token) => _call('POST', '/me/devices', body: {'token': token});

  Future<List<EventItem>> events() async =>
      ((await _call('GET', '/events')) as List).map((e) => EventItem.fromJson(e)).toList();
  Future<SignalSummary?> latest() async {
    final j = await _call('GET', '/signals/latest');
    return j == null ? null : SignalSummary.fromJson(j);
  }

  Future<List<SignalSummary>> history() async =>
      ((await _call('GET', '/signals')) as List).map((e) => SignalSummary.fromJson(e)).toList();
  Future<SignalSummary> signal(int id) async => SignalSummary.fromJson(await _call('GET', '/signals/$id'));
  Future<List<SignalSummary>> feed(DateTime since) async =>
      ((await _call('GET', '/signals/feed', query: {'since': since.toUtc().toIso8601String()})) as List)
          .map((e) => SignalSummary.fromJson(e))
          .toList();
  Future<Performance> performance() async => Performance.fromJson(await _call('GET', '/performance'));

  Future<void> changePassword(String current, String next) async {
    final j = await _call('POST', '/me/password', body: {'current_password': current, 'new_password': next});
    await Store.setToken(j['token']); // the old token stops working when the password changes
  }

  // ---- London / New York session signals
  Future<SessionsOverview> sessions() async =>
      SessionsOverview.fromJson(((await _call('GET', '/sessions')) as Map).cast<String, dynamic>());
  Future<List<SessionTrade>> sessionFeed(int afterId) async =>
      ((await _call('GET', '/sessions/feed', query: {'after_id': '$afterId'})) as List)
          .map((e) => SessionTrade.fromJson((e as Map).cast<String, dynamic>()))
          .toList();

  // ---- admin (the server refuses these for anyone who is not an admin)
  Future<List<AdminUser>> adminUsers({String? status}) async =>
      ((await _call('GET', '/admin/users', query: {'status': ?status})) as List)
          .map((e) => AdminUser.fromJson((e as Map).cast<String, dynamic>()))
          .toList();

  /// approve, reject, suspend, reactivate, deactivate, reset-access, delete.
  /// Returns the temporary password for reset-access, otherwise null.
  Future<String?> adminUserAction(int id, String action) async {
    final j = await _call('POST', '/admin/users/$id/$action');
    return j is Map ? j['temporary_password'] as String? : null;
  }

  Future<Map<String, dynamic>> adminStatus() async => ((await _call('GET', '/admin/status')) as Map).cast<String, dynamic>();
  Future<Map<String, dynamic>> adminSettings() async =>
      ((await _call('GET', '/admin/settings')) as Map).cast<String, dynamic>();
  Future<Map<String, dynamic>> adminSaveSettings(Map<String, dynamic> body) async =>
      ((await _call('PUT', '/admin/settings', body: body)) as Map).cast<String, dynamic>();
  Future<void> adminRunResearch(String eventKey) => _call('POST', '/admin/research/$eventKey');
}

final api = Api();
