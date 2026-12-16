/// Build-time configuration. Nothing secret lives in the app.
///
/// Build with:  flutter build apk --release --dart-define=API_BASE=https://your-server.example.com
/// The server address can also be changed on the sign-in screen ("Server").
/// Shown on the Account screen so you can check which version is installed.
const String appVersion = '1.3.0';

const String defaultApiBase = String.fromEnvironment('API_BASE', defaultValue: '');

/// Optional Firebase (free) push. If these are empty the app checks for new
/// signals itself every 15 minutes instead. See docs/08-DEPLOYMENT.md.
const String fcmApiKey = String.fromEnvironment('FCM_API_KEY', defaultValue: '');
const String fcmAppId = String.fromEnvironment('FCM_APP_ID', defaultValue: '');
const String fcmSenderId = String.fromEnvironment('FCM_SENDER_ID', defaultValue: '');
const String fcmProjectId = String.fromEnvironment('FCM_PROJECT_ID', defaultValue: '');

bool get fcmConfigured => fcmApiKey.isNotEmpty && fcmAppId.isNotEmpty && fcmSenderId.isNotEmpty && fcmProjectId.isNotEmpty;
