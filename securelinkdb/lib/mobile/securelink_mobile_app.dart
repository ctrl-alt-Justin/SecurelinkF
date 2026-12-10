import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../services/ble_provisioning_service.dart';
import 'screens/incidents_screen.dart';
import 'services/mobile_server_service.dart';
import 'widgets/mobile_components.dart';
import 'widgets/mobile_splash_screen.dart';
import 'widgets/pair_mobile_modal.dart';

class SecureLinkMobileApp extends StatefulWidget {
  final String? initialHost;
  final int? initialPort;

  const SecureLinkMobileApp({
    super.key,
    this.initialHost,
    this.initialPort,
  });

  @override
  State<SecureLinkMobileApp> createState() => _SecureLinkMobileAppState();
}

class _SecureLinkMobileAppState extends State<SecureLinkMobileApp>
    with WidgetsBindingObserver {
  final MobileServerService _serverService = MobileServerService();
  final BleProvisioningService _bleService = BleProvisioningService();
  bool _showSplash = true;
  double _splashOpacity = 1.0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    if (widget.initialHost != null) {
      _serverService.updateHost(widget.initialHost!, widget.initialPort);
    } else {
      _serverService.connect();
    }
    _serverService.addListener(_onServiceChanged);
    _bleService.addListener(_onServiceChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _bleService.autoReconnectSavedPin(silent: true);
    });

    Future.delayed(const Duration(milliseconds: 1800), () {
      if (mounted) {
        setState(() => _splashOpacity = 0.0);
        Future.delayed(const Duration(milliseconds: 300), () {
          if (mounted) {
            setState(() => _showSplash = false);
          }
        });
      }
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _serverService.removeListener(_onServiceChanged);
    _bleService.removeListener(_onServiceChanged);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _bleService.onAppResumed();
    }
  }

  void _onServiceChanged() {
    if (mounted) setState(() {});
  }

  void _openPairCentralSystem(BuildContext ctx) {
    showModalBottomSheet<void>(
      context: ctx,
      isScrollControlled: true,
      backgroundColor: MobileDesignSystem.surfaceSheet,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (_) => PairMobileCentralSystemModal(
        service: _serverService,
        onPaired: () {
          if (mounted) setState(() {});
        },
      ),
    );
  }

  void _openAlertDossier(BuildContext ctx, IncidentReport alert) {
    _serverService.clearLatestAlert();
    showModalBottomSheet<void>(
      context: ctx,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => IncidentDossierSheet(
        incident: alert,
        service: _serverService,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    SystemChrome.setSystemUIOverlayStyle(
      const SystemUiOverlayStyle(
        statusBarColor: Colors.transparent,
        statusBarIconBrightness: Brightness.light,
        systemNavigationBarColor: MobileDesignSystem.bgDark,
        systemNavigationBarIconBrightness: Brightness.light,
      ),
    );

    return MaterialApp(
      title: 'SecureLink',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        brightness: Brightness.dark,
        scaffoldBackgroundColor: MobileDesignSystem.bgDark,
        colorScheme: const ColorScheme.dark(
          primary: MobileDesignSystem.primaryGreen,
          secondary: MobileDesignSystem.primaryGreenMint,
          surface: MobileDesignSystem.surface1,
        ),
        fontFamily: 'Segoe UI',
        useMaterial3: true,
      ),
      home: Builder(
        builder: (homeCtx) => PopScope(
          canPop: !_bleService.isPinConnected,
          onPopInvokedWithResult: (didPop, _) {
            if (!didPop && _bleService.isPinConnected) {
              _bleService.moveAppToBackground();
            }
          },
          child: Stack(
            children: [
              Scaffold(
                backgroundColor: MobileDesignSystem.bgDark,
                resizeToAvoidBottomInset: true,
                body: Column(
                  children: [
                    if (_serverService.latestAlert != null)
                      SafeArea(
                        bottom: false,
                        child: _buildUrgentAlertBanner(
                          homeCtx,
                          _serverService.latestAlert!,
                        ),
                      ),
                    Expanded(
                      child: LiveMonitorScreen(
                        service: _serverService,
                        onOpenPairingModal: () => _openPairCentralSystem(homeCtx),
                      ),
                    ),
                  ],
                ),
              ),
              if (_showSplash)
                Positioned.fill(
                  child: AnimatedOpacity(
                    opacity: _splashOpacity,
                    duration: const Duration(milliseconds: 300),
                    curve: Curves.easeOut,
                    child: const MobileSplashScreen(),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildUrgentAlertBanner(BuildContext ctx, IncidentReport alert) {
    final alertColor = alert.isDanger
        ? MobileDesignSystem.statusDanger
        : MobileDesignSystem.statusThreat;

    return Container(
      margin: const EdgeInsets.fromLTRB(16, 8, 16, 4),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: alertColor.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: alertColor.withValues(alpha: 0.45), width: 1),
      ),
      child: Row(
        children: [
          Icon(Icons.warning_amber_rounded, color: alertColor, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: InkWell(
              onTap: () => _openAlertDossier(ctx, alert),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    'LIVE ALERT • ${alert.severityLabel} • ${alert.deviceId}',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: MobileDesignSystem.mono(
                      fontSize: 10.5,
                      fontWeight: FontWeight.w800,
                      color: alertColor,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    alert.transcript.isNotEmpty
                        ? '"${alert.transcript}"'
                        : 'Suspicious audio activity detected',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      color: Colors.white,
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
              ),
            ),
          ),
          IconButton(
            onPressed: () => _serverService.clearLatestAlert(),
            icon: const Icon(Icons.close_rounded, size: 17, color: Colors.white60),
            padding: EdgeInsets.zero,
            constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
          ),
        ],
      ),
    );
  }
}
