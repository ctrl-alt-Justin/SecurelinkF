import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:window_manager/window_manager.dart';
import 'mobile/securelink_mobile_app.dart';
import 'mobile/services/mobile_server_service.dart';
import 'services/ble_provisioning_service.dart';

void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setSystemUIOverlayStyle(
    const SystemUiOverlayStyle(
      statusBarColor: Colors.transparent,
      statusBarIconBrightness: Brightness.light,
      systemNavigationBarColor: Color(0xFF0A0C10),
      systemNavigationBarIconBrightness: Brightness.light,
    ),
  );
  await MobileServerService().init();
  await BleProvisioningService().init(
    shouldSkipAutoReconnect: () =>
        MobileServerService().isConnected &&
        MobileServerService().hasConnectedPin,
  );

  // If previewing on desktop, set a realistic mobile phone window dimension
  if (!kIsWeb && (Platform.isWindows || Platform.isLinux || Platform.isMacOS)) {
    try {
      await windowManager.ensureInitialized();
      const options = WindowOptions(
        size: Size(412, 880),
        minimumSize: Size(360, 740),
        center: true,
        backgroundColor: Color(0xFF0A0C10),
        skipTaskbar: false,
        title: 'SecureLink Companion',
      );

      await windowManager.waitUntilReadyToShow(options, () async {
        await windowManager.show();
        await windowManager.focus();
      });
    } catch (_) {}
  }

  runApp(const SecureLinkMobileApp());
}
