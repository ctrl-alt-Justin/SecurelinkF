import 'dart:async';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../services/ble_provisioning_service.dart';
import '../models/device_model.dart';
import '../services/mobile_server_service.dart';
import '../widgets/mobile_components.dart';
import '../widgets/pair_mobile_modal.dart';

enum _SeverityFilter { all, danger, threat, warning }

const MethodChannel _nativeShareChannel = MethodChannel('securelink/native_share');

class LiveMonitorScreen extends StatefulWidget {
  final MobileServerService service;
  final VoidCallback? onOpenPairingModal;

  const LiveMonitorScreen({
    super.key,
    required this.service,
    this.onOpenPairingModal,
  });

  @override
  State<LiveMonitorScreen> createState() => _LiveMonitorScreenState();
}

class _LiveMonitorScreenState extends State<LiveMonitorScreen> {
  final BleProvisioningService _bleService = BleProvisioningService();
  int _selectedTab = 0;
  _SeverityFilter _severityFilter = _SeverityFilter.all;
  final AudioPlayer _audioPlayer = AudioPlayer();
  StreamSubscription<PlayerState>? _stateSub;
  StreamSubscription<void>? _completeSub;
  String? _currentlyPlayingId;
  PlayerState _playerState = PlayerState.stopped;
  bool _isSyncing = false;
  bool _isTogglingBleMute = false;

  @override
  void initState() {
    super.initState();
    widget.service.addListener(_onServiceChanged);
    _bleService.addListener(_onServiceChanged);
    try {
      _stateSub = _audioPlayer.onPlayerStateChanged.listen((state) {
        if (mounted) {
          setState(() {
            _playerState = state;
            if (state == PlayerState.stopped || state == PlayerState.completed) {
              _currentlyPlayingId = null;
            }
          });
        }
      });
      _completeSub = _audioPlayer.onPlayerComplete.listen((_) {
        if (mounted) {
          setState(() {
            _playerState = PlayerState.stopped;
            _currentlyPlayingId = null;
          });
        }
      });
    } catch (_) {}
  }

  @override
  void didUpdateWidget(covariant LiveMonitorScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.service != widget.service) {
      oldWidget.service.removeListener(_onServiceChanged);
      widget.service.addListener(_onServiceChanged);
    }
  }

  void _onServiceChanged() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    widget.service.removeListener(_onServiceChanged);
    _bleService.removeListener(_onServiceChanged);
    _stateSub?.cancel();
    _completeSub?.cancel();
    try {
      _audioPlayer.stop();
      _audioPlayer.dispose();
    } catch (_) {}
    super.dispose();
  }

  Future<void> _toggleAudio(String incidentId, String? audioUrl) async {
    if (audioUrl == null || audioUrl.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          backgroundColor: MobileDesignSystem.surface1,
          content: Text('Audio evidence not available on server.'),
          duration: Duration(seconds: 2),
        ),
      );
      return;
    }

    // Rewrite /recordings/ and /api/review/audio/ onto active baseHttpUrl
    final resolvedUrl = widget.service.resolveMediaUrl(
      audioUrl,
      fallbackPath: '/recordings/audio/$audioUrl',
    );

    if (_currentlyPlayingId == incidentId && _playerState == PlayerState.playing) {
      await _audioPlayer.pause();
      return;
    }

    setState(() => _currentlyPlayingId = incidentId);
    try {
      await _audioPlayer.stop();
      await _audioPlayer.play(UrlSource(resolvedUrl));
    } catch (e) {
      if (mounted) {
        setState(() {
          _currentlyPlayingId = null;
          _playerState = PlayerState.stopped;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            backgroundColor: MobileDesignSystem.statusDanger,
            content: Text('Error playing audio: $e'),
          ),
        );
      }
    }
  }

  void _selectTab(int index) {
    final clamped = index.clamp(0, 2);
    if (_selectedTab == 2 && clamped != 2) {
      FocusScope.of(context).unfocus();
    }
    setState(() => _selectedTab = clamped);
  }

  void _openPinNetworkSetup() {
    _selectTab(2);
  }

  void _openQrPairing() {
    if (widget.onOpenPairingModal != null) {
      widget.onOpenPairingModal!();
      return;
    }
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: MobileDesignSystem.surfaceSheet,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (_) => PairMobileCentralSystemModal(
        service: widget.service,
        onPaired: () {
          if (mounted) setState(() {});
        },
      ),
    );
  }

  void _openProtectedProfilesSheet() {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => ProtectedProfilesSheet(service: widget.service),
    );
  }

  Future<void> _openIncidentDossier(IncidentReport inc) async {
    if (_playerState == PlayerState.playing) {
      try {
        await _audioPlayer.pause();
      } catch (_) {}
    }
    if (!mounted) return;
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => IncidentDossierSheet(
        incident: inc,
        service: widget.service,
      ),
    );
  }

  Future<void> _handleSyncPin() async {
    if (_isSyncing) return;
    setState(() => _isSyncing = true);
    await widget.service.syncPinStatus();
    if (_bleService.isPinConnected) {
      await _bleService.requestPinStatus();
    }
    if (mounted) {
      setState(() => _isSyncing = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          backgroundColor: MobileDesignSystem.surface1,
          content: Text(
            'Pin telemetry & incident feed synced.',
            style: TextStyle(color: MobileDesignSystem.primaryGreenMint),
          ),
          duration: Duration(seconds: 2),
        ),
      );
    }
  }

  Future<void> _toggleMute({
    required bool pinLiveServer,
    String? pinId,
    required bool currentlyMuted,
  }) async {
    if (pinLiveServer) {
      await widget.service.setPinMuted(!currentlyMuted, pinId: pinId);
      return;
    }
    if (!_bleService.isPinConnected || _isTogglingBleMute) return;
    setState(() => _isTogglingBleMute = true);
    final ok = await _bleService.setPinMuted(!currentlyMuted);
    if (!mounted) return;
    setState(() => _isTogglingBleMute = false);
    if (!ok) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: MobileDesignSystem.statusDanger,
          content: Text(
            _bleService.lastControlError ??
                'Failed to update mute state over Bluetooth.',
          ),
        ),
      );
    }
  }

  bool _bleMatches(DeviceStatus? pin) {
    if (!_bleService.isPinConnected) return false;
    final id = (_bleService.connectedPinState?.deviceId ??
            _bleService.connectedPinId ?? '')
        .trim()
        .toUpperCase();
    return id.isNotEmpty && (pin == null || pin.id.toUpperCase() == id);
  }

  DeviceStatus? get _heroPin {
    final primary = widget.service.primaryConnectedPin;
    if (primary != null) return primary;
    final paired = widget.service.pairedDevices;
    if (paired.isNotEmpty) return paired.first;
    final all = widget.service.allDevices;
    if (all.isNotEmpty) return all.first;
    return null;
  }

  List<IncidentReport> get _baseFeedPool {
    return widget.service.importantIncidents
        .where((i) => i.isDanger || i.isThreat || i.isWarning)
        .toList();
  }

  List<IncidentReport> get _filteredFeed {
    final pool = _baseFeedPool;
    if (widget.service.isActiveProfileTrustedContact) {
      return pool;
    }
    switch (_severityFilter) {
      case _SeverityFilter.all:
        return pool;
      case _SeverityFilter.danger:
        return pool.where((i) => i.isDanger).toList();
      case _SeverityFilter.threat:
        return pool.where((i) => i.isThreat).toList();
      case _SeverityFilter.warning:
        return pool.where((i) => i.isWarning).toList();
    }
  }

  Color _severityColor(IncidentReport inc) {
    if (inc.isDanger) return MobileDesignSystem.statusDanger;
    if (inc.isThreat) return MobileDesignSystem.statusThreat;
    if (inc.isWarning) return MobileDesignSystem.statusWarning;
    return MobileDesignSystem.primaryGreen;
  }

  @override
  Widget build(BuildContext context) {
    final baseFeed = _baseFeedPool;
    final filtered = _filteredFeed;
    final int dangerCount = baseFeed.where((i) => i.isDanger).length;
    final bool serverOnline = widget.service.isConnected;
    final pin = _heroPin;
    final bool pinLiveServer =
        serverOnline && pin != null && pin.hasDirectHubConnection;
    final bool bleMatchesPin = _bleMatches(pin);
    final bool pinLiveBle = !pinLiveServer && bleMatchesPin;
    final bool pinLive = pinLiveServer || pinLiveBle;
    final bool isMuted = pinLiveServer
        ? (widget.service.isPinMutedFor(pin.id) || pin.muted)
        : (pinLiveBle ? _bleService.isConnectedPinMuted : false);
    const backdropGlow = MobileDesignSystem.primaryGreenMint;

    return Stack(
      children: [
        Positioned.fill(
          child: IgnorePointer(
            child: TacticalBackdrop(glowColor: backdropGlow),
          ),
        ),
        Scaffold(
          backgroundColor: Colors.transparent,
          resizeToAvoidBottomInset: true,
          body: SafeArea(
            bottom: false,
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _buildTopBar(),
                      const SizedBox(height: 8),
                      _buildProfileSwitcherRow(),
                    ],
                  ),
                ),
                Expanded(
                  child: IndexedStack(
                    index: _selectedTab,
                    children: [
                      _buildMonitorTab(
                        baseFeed,
                        serverOnline,
                        pinLive,
                        pinLiveBle,
                        isMuted,
                      ),
                      _buildIncidentsTab(baseFeed, filtered),
                      _buildNetworkTab(),
                    ],
                  ),
                ),
              ],
            ),
          ),
          bottomNavigationBar: FloatingGlassBottomNavBar(
            selectedIndex: _selectedTab,
            onTabSelected: _selectTab,
            incidentCount: baseFeed.length,
            dangerCount: dangerCount,
          ),
        ),
      ],
    );
  }

  Widget _buildMonitorTab(
    List<IncidentReport> baseFeed,
    bool serverOnline,
    bool pinLive,
    bool pinLiveBle,
    bool isMuted,
  ) {
    return RefreshIndicator(
      color: MobileDesignSystem.primaryGreen,
      backgroundColor: MobileDesignSystem.surface1,
      onRefresh: _handleSyncPin,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
        children: [
          const Text(
            'Badge status',
            style: TextStyle(fontSize: 19, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 10),
          _buildHeroPinCard(),
          const SizedBox(height: 12),
          _buildPipelineReadinessStrip(serverOnline, pinLive, pinLiveBle, isMuted),
          const SizedBox(height: 16),
          Row(
            children: [
              Expanded(
                child: Text(
                  'Latest alert',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: MobileDesignSystem.mono(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: Colors.white70,
                    letterSpacing: 0.2,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              GestureDetector(
                onTap: () => _selectTab(1),
                child: Text(
                  'View All (${baseFeed.length}) →',
                  style: const TextStyle(
                    color: MobileDesignSystem.primaryGreenMint,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (baseFeed.isEmpty)
            _buildEmptyFeedState(compact: true)
          else
            _buildIncidentCard(baseFeed.first),
        ],
      ),
    );
  }

  Widget _buildPipelineReadinessStrip(
    bool serverOnline,
    bool pinLive,
    bool pinLiveBle,
    bool isMuted,
  ) {
    Widget item({
      required String title,
      required String status,
      required Color color,
    }) {
      return Expanded(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 6),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: Colors.white54,
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Container(
                    width: 6,
                    height: 6,
                    decoration: BoxDecoration(
                      color: color,
                      shape: BoxShape.circle,
                    ),
                  ),
                  const SizedBox(width: 5),
                  Expanded(
                    child: Text(
                      status,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: MobileDesignSystem.mono(
                        fontSize: 10,
                        fontWeight: FontWeight.w800,
                        color: color,
                        letterSpacing: 0.3,
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      );
    }

    final bool plain = widget.service.isPlainLanguageMode;
    final bleState = _bleService.connectedPinState;
    final Color serverColor = serverOnline
        ? MobileDesignSystem.primaryGreenMint
        : MobileDesignSystem.statusDanger;
    final String serverState = plain
        ? (serverOnline ? 'Connected' : 'Offline')
        : (!serverOnline
            ? 'OFFLINE'
            : (widget.service.isDirectCloudTunnel ? 'TUNNEL' : 'LAN'));

    final Color fsColor = pinLiveBle
        ? (isMuted
            ? MobileDesignSystem.warmAmber
            : MobileDesignSystem.primaryGreenMint)
        : (pinLive
            ? MobileDesignSystem.primaryGreenMint
            : (!serverOnline
                ? MobileDesignSystem.warmAmber
                : const Color(0xFF94A3B8)));
    final String fsState = pinLiveBle
        ? (plain
            ? (isMuted ? 'Paused' : 'Ready')
            : (isMuted
                ? 'PAUSED'
                : (bleState?.recording == true ? 'RECORDING' : 'OFFLINE REC')))
        : (plain
            ? (pinLive ? 'Ready' : 'Unknown')
            : (pinLive ? 'STANDBY' : (!serverOnline ? 'BUFFERING' : 'IDLE')));

    final Color camColor = !pinLive
        ? const Color(0xFF94A3B8)
        : (isMuted
            ? MobileDesignSystem.warmAmber
            : MobileDesignSystem.primaryGreenMint);
    final String camState = plain
        ? (!pinLive ? 'Unknown' : (isMuted ? 'Paused' : 'Ready'))
        : (!pinLive
            ? 'SLEEP'
            : (isMuted ? 'PAUSED' : (pinLiveBle ? 'STANDBY' : 'ARMED')));

    return TopLitGlassCard(
      radius: 14,
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 10),
      showElevationShadow: false,
      child: IntrinsicHeight(
        child: Row(
          children: [
            item(
              title: plain ? 'Dashboard' : 'Central Server',
              status: serverState,
              color: serverColor,
            ),
            VerticalDivider(
              width: 1,
              thickness: 1,
              color: Colors.white.withValues(alpha: 0.08),
            ),
            item(
              title: plain ? 'Badge storage' : 'Local LittleFS',
              status: fsState,
              color: fsColor,
            ),
            VerticalDivider(
              width: 1,
              thickness: 1,
              color: Colors.white.withValues(alpha: 0.08),
            ),
            item(
              title: plain ? 'Camera' : 'OV3660 Camera',
              status: camState,
              color: camColor,
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildIncidentsTab(
    List<IncidentReport> baseFeed,
    List<IncidentReport> filtered,
  ) {
    final bool isTrustedReadOnly = widget.service.isActiveProfileTrustedContact;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Alert history',
                style: TextStyle(fontSize: 19, fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 10),
              if (isTrustedReadOnly)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                  decoration: BoxDecoration(
                    color: MobileDesignSystem.warmAmber.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(11),
                    border: Border.all(
                      color: MobileDesignSystem.warmAmber.withValues(alpha: 0.38),
                    ),
                  ),
                  child: Row(
                    children: [
                      const Icon(
                        Icons.lock_outline_rounded,
                        size: 14,
                        color: MobileDesignSystem.warmAmber,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'Trusted Contact Scope • Emergency (DANGER 8.0+) Alerts Only',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: MobileDesignSystem.mono(
                            fontSize: 10.5,
                            fontWeight: FontWeight.w700,
                            color: const Color(0xFFFDE68A),
                          ),
                        ),
                      ),
                    ],
                  ),
                )
              else
                _buildFilterChips(baseFeed),
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: Text(
                      'Flagged events',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: MobileDesignSystem.mono(
                        fontSize: 11,
                        fontWeight: FontWeight.w700,
                        color: Colors.white54,
                        letterSpacing: 0.9,
                      ),
                    ),
                  ),
                  Text(
                    '${filtered.length} shown',
                    style: MobileDesignSystem.mono(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: Colors.white38,
                      letterSpacing: 0.6,
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
        Expanded(
          child: RefreshIndicator(
            color: MobileDesignSystem.primaryGreen,
            backgroundColor: MobileDesignSystem.surface1,
            onRefresh: _handleSyncPin,
            child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 2, 16, 24),
              children: filtered.isEmpty
                  ? [_buildEmptyFeedState()]
                  : filtered.map(_buildIncidentCard).toList(),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildNetworkTab() {
    return PinNetworkSetupSheet(
      service: widget.service,
      onOpenPairingModal: widget.onOpenPairingModal,
      embeddedInTab: true,
    );
  }

  Widget _buildTopBar() {
    final isOnline = widget.service.isConnected;
    final statusColor = isOnline
        ? MobileDesignSystem.primaryGreenMint
        : MobileDesignSystem.warmAmber;
    final statusLabel = isOnline ? 'Dashboard connected' : 'Dashboard offline';

    Widget topBarActionButton({
      required String tooltip,
      required IconData icon,
      required Color iconColor,
      required VoidCallback onTap,
      bool active = false,
    }) {
      return Tooltip(
        message: tooltip,
        child: Container(
          width: 40,
          height: 40,
          padding: const EdgeInsets.all(1.0),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: active
                  ? [
                      MobileDesignSystem.primaryGreen.withValues(alpha: 0.55),
                      MobileDesignSystem.primaryGreen.withValues(alpha: 0.14),
                    ]
                  : [
                      Colors.white.withValues(alpha: 0.16),
                      Colors.white.withValues(alpha: 0.04),
                    ],
            ),
          ),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(11),
            child: Container(
              decoration: const BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    MobileDesignSystem.surfaceGradTop,
                    MobileDesignSystem.surfaceGradBottom,
                  ],
                ),
              ),
              child: Material(
                color: Colors.transparent,
                child: InkWell(
                  onTap: onTap,
                  borderRadius: BorderRadius.circular(11),
                  child: Icon(icon, color: iconColor, size: 20),
                ),
              ),
            ),
          ),
        ),
      );
    }

    return Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Row(
                children: [
                  MobileSecureLinkLogo(size: 25),
                  SizedBox(width: 8),
                  Flexible(
                    child: Text(
                      'SecureLink',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        color: Colors.white,
                        fontSize: 24,
                        fontWeight: FontWeight.w800,
                        letterSpacing: -0.6,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 5),
              GestureDetector(
                  onTap: _openPinNetworkSetup,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(
                        color: statusColor.withValues(alpha: 0.42),
                        width: 1,
                      ),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 6.5,
                          height: 6.5,
                          decoration: BoxDecoration(
                            color: statusColor,
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Flexible(
                          child: Text(
                            statusLabel,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontSize: 11.5,
                              fontWeight: FontWeight.w600,
                              color: statusColor,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
              ),
            ],
          ),
        ),
        const SizedBox(width: 8),
        topBarActionButton(
          tooltip: 'Pair with Dashboard QR',
          icon: Icons.qr_code_scanner_rounded,
          iconColor: MobileDesignSystem.primaryGreenMint,
          onTap: _openQrPairing,
        ),
        const SizedBox(width: 8),
        topBarActionButton(
          tooltip: 'Network & Pin Setup',
          icon: Icons.settings_outlined,
          iconColor: _selectedTab == 2
              ? MobileDesignSystem.primaryGreenMint
              : Colors.white70,
          onTap: _openPinNetworkSetup,
          active: _selectedTab == 2,
        ),
      ],
    );
  }

  Widget _buildProfileSwitcherRow() {
    final profile = widget.service.activeProfile;
    final bool isTrusted = profile.isTrustedContact;
    final bool isPlain = widget.service.isPlainLanguageMode;
    final Color roleColor = isTrusted
        ? MobileDesignSystem.warmAmber
        : MobileDesignSystem.primaryGreenMint;

    return Row(
      children: [
        Flexible(
          child: GestureDetector(
            onTap: _openProtectedProfilesSheet,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5.5),
              decoration: BoxDecoration(
                gradient: const LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    MobileDesignSystem.surfaceGradTop,
                    MobileDesignSystem.surfaceGradBottom,
                  ],
                ),
                borderRadius: BorderRadius.circular(18),
                border: Border.all(
                  color: isTrusted
                      ? MobileDesignSystem.warmAmber.withValues(alpha: 0.35)
                      : Colors.white.withValues(alpha: 0.12),
                ),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 6.5,
                    height: 6.5,
                    decoration: BoxDecoration(
                      color: roleColor,
                      shape: BoxShape.circle,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Flexible(
                    child: Text(
                      '${profile.name} • ${profile.category}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 11.5,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const SizedBox(width: 3),
                  const Icon(
                    Icons.keyboard_arrow_down_rounded,
                    size: 16,
                    color: Colors.white70,
                  ),
                ],
              ),
            ),
          ),
        ),
        const SizedBox(width: 8),
        GestureDetector(
          onTap: _openProtectedProfilesSheet,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
            decoration: BoxDecoration(
              color: roleColor.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: roleColor.withValues(alpha: 0.32)),
            ),
            child: Text(
              isTrusted
                  ? 'TRUSTED CONTACT'
                  : (isPlain ? 'Simple view' : profile.roleBadgeLabel),
              style: MobileDesignSystem.mono(
                fontSize: 9.5,
                fontWeight: FontWeight.w800,
                color: roleColor,
                letterSpacing: 0.4,
              ),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildHeroPinCard() {
    final pin = _heroPin;
    final profile = widget.service.activeProfile;
    final bool plain = widget.service.isPlainLanguageMode;
    final bool isTrustedReadOnly = profile.isTrustedContact;
    final bool serverOnline = widget.service.isConnected;
    final bool pinLiveServer =
        serverOnline && pin != null && pin.hasDirectHubConnection;
    final bool bleMatchesPin = _bleMatches(pin);
    final bool pinLiveBle = !pinLiveServer && bleMatchesPin;
    final bool pinLive = pinLiveServer || pinLiveBle;
    final BlePinState? bleState = _bleService.connectedPinState;
    final bool isMuted = pinLiveServer
        ? (widget.service.isPinMutedFor(pin.id) || pin.muted)
        : (pinLiveBle ? _bleService.isConnectedPinMuted : false);
    final bool isChangingMute = _isTogglingBleMute ||
        widget.service.isPinMutePending(pin?.id);
    final bool canMute = pinLive && !isTrustedReadOnly && !isChangingMute;
    final String pinId = pinLiveBle
        ? ((bleState != null && bleState.deviceId.isNotEmpty
                ? bleState.deviceId
                : _bleService.connectedPinId) ??
            (pin?.id ?? (profile.pinId.isNotEmpty ? profile.pinId : 'PIN-UNPAIRED')))
        : (pin?.id ?? (profile.pinId.isNotEmpty ? profile.pinId : 'PIN-UNPAIRED'));

    String transportTag = 'STATUS UNKNOWN';
    if (pinLiveServer) {
      transportTag = pin.connectionSource == 'USB' ? 'USB TO HUB' : 'WI-FI TO HUB';
    } else if (pinLiveBle) {
      transportTag = 'BLUETOOTH CONNECTED';
    }

    final String headerTitle = plain
        ? '${profile.name}\'s Safety Pin • '
            '${pinLiveServer ? "Connected to hub" : (pinLiveBle ? "Bluetooth connected" : "Status unknown")}'
        : '$pinId • $transportTag';

    final Color statusDotColor;
    final Color statusTextColor;
    final String statusText;
    final AcousticWaveformState waveformState;

    if (pinLiveBle) {
      statusDotColor = MobileDesignSystem.warmAmber;
      statusTextColor = MobileDesignSystem.warmAmber;
      statusText = isMuted
          ? 'MIC MUTED'
          : (bleState?.recording == true ? 'RECORDING (BADGE REPORT)' : 'HUB STATUS UNKNOWN');
      waveformState = isMuted
          ? AcousticWaveformState.muted
          : AcousticWaveformState.offline;
    } else if (!serverOnline) {
      statusDotColor = MobileDesignSystem.warmAmber;
      statusTextColor = const Color(0xFFFCD34D);
      statusText = plain ? 'Badge status unavailable' : 'DASHBOARD OFFLINE';
      waveformState = AcousticWaveformState.offline;
    } else if (!pinLiveServer) {
      statusDotColor = MobileDesignSystem.statusDanger;
      statusTextColor = MobileDesignSystem.statusDanger;
      statusText = plain ? 'Badge status unavailable' : 'PIN-TO-HUB STATUS UNKNOWN';
      waveformState = AcousticWaveformState.offline;
    } else if (isMuted) {
      statusDotColor = MobileDesignSystem.warmAmber;
      statusTextColor = MobileDesignSystem.warmAmber;
      statusText = plain ? 'Mic Paused (Privacy Mode)' : 'MIC MUTED';
      waveformState = AcousticWaveformState.muted;
    } else {
      statusDotColor = MobileDesignSystem.primaryGreen;
      statusTextColor = MobileDesignSystem.primaryGreen;
      statusText = plain ? 'Monitoring active' : 'LISTENING';
      waveformState = AcousticWaveformState.listening;
    }

    final int? displayBattery = (pinLiveServer && pin.isBatteryValid)
        ? pin.battery
        : (bleMatchesPin && bleState != null && bleState.batteryPct >= 0 && bleState.batteryPct <= 100
            ? bleState.batteryPct
            : null);
    IconData batteryIconFor(int pct) {
      if (pct >= 85) return Icons.battery_full_rounded;
      if (pct >= 60) return Icons.battery_5_bar_rounded;
      if (pct >= 35) return Icons.battery_3_bar_rounded;
      if (pct >= 15) return Icons.battery_1_bar_rounded;
      return Icons.battery_alert_rounded;
    }
    Color batteryColorFor(int pct) {
      if (pct <= 15) return MobileDesignSystem.statusDanger;
      if (pct <= 30) return MobileDesignSystem.warmAmber;
      return MobileDesignSystem.primaryGreenMint;
    }

    final wifiText = (pinLiveServer && pin.connectionSource == 'ESP32_DIRECT') ||
            (bleMatchesPin && bleState?.wifiConnected == true)
        ? 'Wi-Fi joined'
        : 'Wi-Fi unknown';
    final appHubText = serverOnline
        ? (widget.service.isDirectCloudTunnel ? 'App hub: remote' : 'App hub: local')
        : 'App hub: disconnected';
    final specs = <String>[
      bleMatchesPin ? 'BLE connected' : 'BLE not connected',
      wifiText,
      appHubText,
      if (pinLiveServer && pin.lastSeen != 'Unknown') 'Last seen: ${pin.lastSeen}',
      if (bleMatchesPin && (bleState?.offlineFiles ?? 0) > 0)
        '${bleState!.offlineFiles} queued',
    ];
    final specText = specs.join(' • ');

    return TopLitGlassCard(
      borderTint: isMuted
          ? MobileDesignSystem.warmAmber
          : ((!serverOnline && !bleMatchesPin)
              ? MobileDesignSystem.warmAmber.withValues(alpha: 0.6)
              : (pinLiveBle
                  ? MobileDesignSystem.primaryGreen.withValues(alpha: 0.55)
                  : null)),
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      headerTitle,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: plain
                          ? const TextStyle(
                              fontSize: 14,
                              fontWeight: FontWeight.w800,
                              color: Colors.white,
                            )
                          : MobileDesignSystem.mono(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w700,
                              color: Colors.white,
                              letterSpacing: 0.4,
                            ),
                    ),
                    const SizedBox(height: 5),
                    Row(
                      children: [
                        Container(
                          width: 7,
                          height: 7,
                          decoration: BoxDecoration(
                            color: statusDotColor,
                            shape: BoxShape.circle,
                            boxShadow: pinLive
                                ? [
                                    BoxShadow(
                                      color:
                                          statusDotColor.withValues(alpha: 0.6),
                                      blurRadius: 6,
                                    ),
                                  ]
                                : null,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Flexible(
                          child: Text(
                            statusText,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: MobileDesignSystem.mono(
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              color: statusTextColor,
                              letterSpacing: 0.6,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 10),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  MiniAcousticWaveform(state: waveformState),
                  ...[
                    const SizedBox(height: 6),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 3,
                      ),
                      decoration: BoxDecoration(
                        color: MobileDesignSystem.bgDark.withValues(alpha: 0.65),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(
                          color: MobileDesignSystem.surfaceBorder,
                        ),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            displayBattery == null
                                ? Icons.battery_unknown_rounded
                                : (pinLiveServer && pin.isBatteryValid
                                    ? pin.batteryIcon
                                    : batteryIconFor(displayBattery)),
                            size: 14,
                            color: displayBattery == null
                                ? Colors.white54
                                : (pinLiveServer && pin.isBatteryValid
                                    ? pin.batteryColor
                                    : batteryColorFor(displayBattery)),
                          ),
                          const SizedBox(width: 4),
                          Text(
                            displayBattery == null ? 'Unknown' : '$displayBattery%',
                            style: MobileDesignSystem.mono(
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              color: Colors.white,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ],
              ),
            ],
          ),
          const SizedBox(height: 11),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            decoration: BoxDecoration(
              color: MobileDesignSystem.filterTrackBg,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(
                color: Colors.white.withValues(alpha: 0.05),
              ),
            ),
            child: Row(
              children: [
                Icon(
                  Icons.graphic_eq_rounded,
                  size: 13,
                  color: pinLive && !isMuted
                      ? MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.8)
                      : Colors.white38,
                ),
                const SizedBox(width: 7),
                Expanded(
                  child: Text(
                    specText,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: MobileDesignSystem.mono(
                      fontSize: 10,
                      fontWeight: FontWeight.w600,
                      color: Colors.white54,
                      letterSpacing: 0.4,
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (isTrustedReadOnly) ...[
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
              decoration: BoxDecoration(
                color: MobileDesignSystem.warmAmber.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: MobileDesignSystem.warmAmber.withValues(alpha: 0.40),
                ),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(
                    Icons.lock_outline_rounded,
                    size: 13,
                    color: MobileDesignSystem.warmAmber,
                  ),
                  const SizedBox(width: 6),
                  Flexible(
                    child: Text(
                      'View-Only • Trusted Contact',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: MobileDesignSystem.mono(
                        fontSize: 10.5,
                        fontWeight: FontWeight.w700,
                        color: const Color(0xFFFDE68A),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
          const SizedBox(height: 12),
          AnimatedContainer(
            duration: const Duration(milliseconds: 200),
            width: double.infinity,
            height: 54,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(13),
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: !canMute
                    ? const [Color(0xFF172920), Color(0xFF0F211B)]
                    : (isMuted
                        ? const [
                            MobileDesignSystem.warmAmber,
                            MobileDesignSystem.amberDark,
                          ]
                        : const [
                            MobileDesignSystem.ctaDarkTop,
                            MobileDesignSystem.ctaDarkBottom,
                          ]),
              ),
              border: Border.all(
                color: !canMute
                    ? Colors.white.withValues(alpha: 0.08)
                    : (isMuted
                        ? const Color(0xFFFBBF24).withValues(alpha: 0.75)
                        : MobileDesignSystem.primaryGreen.withValues(alpha: 0.45)),
                width: 1.1,
              ),
              boxShadow: !canMute
                  ? null
                  : [
                      if (isMuted)
                        BoxShadow(
                          color: MobileDesignSystem.warmAmber.withValues(alpha: 0.34),
                          blurRadius: 18,
                          offset: const Offset(0, 6),
                        )
                      else
                        BoxShadow(
                          color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.14),
                          blurRadius: 16,
                          offset: const Offset(0, 4),
                        ),
                    ],
            ),
            child: Material(
              color: Colors.transparent,
              child: InkWell(
                onTap: canMute
                    ? () => _toggleMute(
                          pinLiveServer: pinLiveServer,
                          pinId: pin?.id,
                          currentlyMuted: isMuted,
                        )
                    : null,
                borderRadius: BorderRadius.circular(13),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 14),
                  child: Center(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          if (isChangingMute) ...[
                            SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: isMuted
                                    ? const Color(0xFF071511)
                                    : MobileDesignSystem.primaryGreenMint,
                              ),
                            ),
                            const SizedBox(width: 9),
                          ] else if (canMute && !isMuted) ...[
                            Container(
                              width: 28,
                              height: 28,
                              decoration: BoxDecoration(
                                color: MobileDesignSystem.primaryGreen
                                    .withValues(alpha: 0.20),
                                shape: BoxShape.circle,
                                border: Border.all(
                                  color: MobileDesignSystem.primaryGreen
                                      .withValues(alpha: 0.55),
                                ),
                                boxShadow: [
                                  BoxShadow(
                                    color: MobileDesignSystem.primaryGreen
                                        .withValues(alpha: 0.35),
                                    blurRadius: 10,
                                  ),
                                ],
                              ),
                              child: const Icon(
                                Icons.mic_off_rounded,
                                size: 15,
                                color: MobileDesignSystem.primaryGreenMint,
                              ),
                            ),
                            const SizedBox(width: 10),
                          ] else ...[
                            Icon(
                              isTrustedReadOnly
                                  ? Icons.lock_outline_rounded
                                  : Icons.mic_off_rounded,
                              size: 19,
                              color: canMute
                                  ? const Color(0xFF071511)
                                  : Colors.white38,
                            ),
                            const SizedBox(width: 9),
                          ],
                          Text(
                            (pinLiveServer
                                 ? widget.service.pinMuteFeedback(pin?.id)
                                 : null) ??
                             (isChangingMute
                                ? 'UPDATING PIN MIC...'
                                : (isTrustedReadOnly
                                    ? 'HARDWARE LOCKED'
                                    : (!pinLive
                                        ? (!serverOnline
                                            ? (plain
                                                ? 'WAITING FOR NETWORK'
                                                : 'CENTRAL OFFLINE')
                                            : (plain
                                                ? 'Badge offline'
                                                : 'PIN OFFLINE'))
                                        : (isMuted
                                            ? (plain
                                                ? 'MIC PAUSED • TAP TO RESUME'
                                                : 'MIC MUTED • TAP TO UNMUTE')
                                            : (plain
                                                ? 'PAUSE PIN MICROPHONE'
                                                : 'MUTE PIN MIC'))))),
                            style: TextStyle(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w900,
                              letterSpacing: 0.5,
                              color: !canMute
                                  ? Colors.white38
                                  : (isMuted
                                      ? const Color(0xFF071511)
                                      : Colors.white),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: SculptedDarkGlassButton(
                  label: plain ? 'Wi-Fi Setup' : 'Switch Pin Wi-Fi',
                  icon: Icons.wifi_rounded,
                  onTap: isTrustedReadOnly ? null : _openPinNetworkSetup,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: SculptedDarkGlassButton(
                  label: 'Sync Pin',
                  icon: Icons.sync_rounded,
                  isLoading: _isSyncing,
                  onTap: _isSyncing ? null : _handleSyncPin,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildFilterChips(List<IncidentReport> baseFeed) {
    final int allCount = baseFeed.length;
    final int dangerCount = baseFeed.where((i) => i.isDanger).length;
    final int threatCount = baseFeed.where((i) => i.isThreat).length;
    final int warningCount = baseFeed.where((i) => i.isWarning).length;

    Widget chip(_SeverityFilter value, String label, int count, {Color? tint}) {
      final active = _severityFilter == value;
      return Padding(
        padding: const EdgeInsets.only(right: 4),
        child: GestureDetector(
          onTap: () => setState(() => _severityFilter = value),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 160),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            decoration: BoxDecoration(
              color: active ? MobileDesignSystem.activePillBg : Colors.transparent,
              borderRadius: BorderRadius.circular(9),
              boxShadow: active
                  ? [
                      BoxShadow(
                        color: Colors.white.withValues(alpha: 0.16),
                        blurRadius: 10,
                      ),
                    ]
                  : null,
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  label,
                  style: MobileDesignSystem.mono(
                    fontSize: 11,
                    fontWeight: FontWeight.w800,
                    color: active ? const Color(0xFF071511) : Colors.white70,
                    letterSpacing: 0.3,
                  ),
                ),
                const SizedBox(width: 5),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
                  decoration: BoxDecoration(
                    color: active
                        ? const Color(0xFF071511).withValues(alpha: 0.12)
                        : (tint ?? Colors.white).withValues(alpha: 0.10),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(
                    '$count',
                    style: MobileDesignSystem.mono(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w800,
                      color: active
                          ? const Color(0xFF071511)
                          : (tint ?? Colors.white60),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      );
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(4),
      decoration: BoxDecoration(
        color: MobileDesignSystem.filterTrackBg,
        borderRadius: BorderRadius.circular(13),
        border: Border.all(
          color: Colors.white.withValues(alpha: 0.06),
          width: 1,
        ),
      ),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: [
            chip(_SeverityFilter.all, 'ALL', allCount),
            chip(
              _SeverityFilter.danger,
              'DANGER',
              dangerCount,
              tint: MobileDesignSystem.statusDanger,
            ),
            chip(
              _SeverityFilter.threat,
              'THREAT',
              threatCount,
              tint: MobileDesignSystem.statusThreat,
            ),
            chip(
              _SeverityFilter.warning,
              'WARNING',
              warningCount,
              tint: MobileDesignSystem.statusWarning,
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEmptyFeedState({bool compact = false}) {
    final bool serverOnline = widget.service.isConnected;
    final Color ringTint = serverOnline
        ? MobileDesignSystem.primaryGreen
        : MobileDesignSystem.warmAmber;
    final Color stepDotColor = serverOnline
        ? MobileDesignSystem.primaryGreenMint
        : MobileDesignSystem.warmAmber;

    Widget readinessStep(String label) {
      return Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 5.5,
            height: 5.5,
            decoration: BoxDecoration(
              color: stepDotColor,
              shape: BoxShape.circle,
            ),
          ),
          const SizedBox(width: 5),
          Text(
            label,
            style: MobileDesignSystem.mono(
              fontSize: 9.5,
              fontWeight: FontWeight.w700,
              color: Colors.white70,
            ),
          ),
        ],
      );
    }

    return TopLitGlassCard(
      padding: compact
          ? const EdgeInsets.fromLTRB(16, 20, 16, 18)
          : const EdgeInsets.fromLTRB(18, 26, 18, 22),
      child: Column(
        children: [
          SizedBox(
            width: compact ? 64 : 78,
            height: compact ? 64 : 78,
            child: Stack(
              alignment: Alignment.center,
              children: [
                Container(
                  width: compact ? 62 : 76,
                  height: compact ? 62 : 76,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: ringTint.withValues(alpha: 0.12),
                      width: 1,
                    ),
                  ),
                ),
                Container(
                  width: compact ? 46 : 56,
                  height: compact ? 46 : 56,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: ringTint.withValues(alpha: 0.06),
                    border: Border.all(
                      color: ringTint.withValues(alpha: 0.24),
                      width: 1,
                    ),
                  ),
                ),
                Container(
                  width: compact ? 34 : 38,
                  height: compact ? 34 : 38,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: ringTint.withValues(alpha: 0.14),
                    border: Border.all(
                      color: ringTint.withValues(alpha: 0.45),
                      width: 1,
                    ),
                  ),
                  child: Icon(
                    serverOnline
                        ? Icons.verified_user_outlined
                        : Icons.cloud_off_rounded,
                    size: compact ? 18 : 20,
                    color: ringTint,
                  ),
                ),
              ],
            ),
          ),
          SizedBox(height: compact ? 10 : 14),
          Text(
            serverOnline
                ? 'No alerts to show'
                : 'Dashboard unavailable',
            textAlign: TextAlign.center,
            style: const TextStyle(
              color: Colors.white,
              fontSize: 15.5,
              fontWeight: FontWeight.w800,
              letterSpacing: -0.2,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            serverOnline
                ? (compact || _severityFilter == _SeverityFilter.all
                    ? 'Flagged events will appear here when available.'
                    : 'No captured incidents match the selected severity filter.')
                : 'Local device offline buffering active — pull down or tap Sync Pin once Central System is reachable.',
            textAlign: TextAlign.center,
            style: const TextStyle(
              color: Colors.white54,
              fontSize: 12,
              height: 1.4,
            ),
          ),
          if (!compact) ...[
            const SizedBox(height: 16),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              decoration: BoxDecoration(
                color: MobileDesignSystem.filterTrackBg,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: Colors.white.withValues(alpha: 0.06),
                ),
              ),
              child: Wrap(
                alignment: WrapAlignment.center,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 10,
                runSpacing: 6,
                children: [
                  readinessStep('Pin Hardware'),
                  readinessStep('AI Context Engine'),
                  readinessStep('Dossier Archive'),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildIncidentCard(IncidentReport inc) {
    final sevColor = _severityColor(inc);
    final sevLabel = inc.severityLabel;
    final isPlayingThis =
        _currentlyPlayingId == inc.id && _playerState == PlayerState.playing;
    final bool hasAudio =
        (inc.audioUrl != null && inc.audioUrl!.isNotEmpty) ||
        (inc.audioFile != null && inc.audioFile!.isNotEmpty);
    final playLabel = isPlayingThis
        ? 'Pause Audio'
        : (inc.duration != null && inc.duration!.isNotEmpty
            ? 'Masked audio (${inc.duration})'
            : 'Masked audio');

    return TopLitGlassCard(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.fromLTRB(17, 14, 15, 14),
      accentColor: sevColor,
      onTap: () => _openIncidentDossier(inc),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
            // Row 1: Severity dot + label + score/10 | timestamp + PHOTO vs AUDIO ONLY badge
            Row(
              children: [
                Expanded(
                  child: Row(
                    children: [
                      Container(
                        width: 6.5,
                        height: 6.5,
                        decoration: BoxDecoration(
                          color: sevColor,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 6),
                      Flexible(
                        child: Text(
                          widget.service.isPlainLanguageMode
                              ? sevLabel
                              : '$sevLabel • ${inc.threatScore.toStringAsFixed(1)}/10',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: MobileDesignSystem.mono(
                            fontSize: 11,
                            fontWeight: FontWeight.w800,
                            color: sevColor,
                            letterSpacing: 0.5,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                Text(
                  inc.shortTime,
                  style: MobileDesignSystem.mono(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: Colors.white54,
                  ),
                ),
                const SizedBox(width: 6),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.06),
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: MobileDesignSystem.surfaceBorder),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        inc.hasSnapshot
                            ? Icons.photo_camera_outlined
                            : Icons.graphic_eq_rounded,
                        size: 11,
                        color: Colors.white60,
                      ),
                      const SizedBox(width: 4),
                      Text(
                        inc.hasSnapshot ? 'PHOTO' : 'AUDIO ONLY',
                        style: MobileDesignSystem.mono(
                          fontSize: 9,
                          fontWeight: FontWeight.w700,
                          color: Colors.white70,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),

            // Row 2: Full-width category title (wraps cleanly on compact phones, no premature truncation)
            Text(
              widget.service.isPlainLanguageMode &&
                      inc.flagType.toLowerCase().contains('ambiguous')
                  ? 'Needs review'
                  : inc.flagType,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                color: Colors.white,
                fontSize: 15.5,
                fontWeight: FontWeight.w800,
                height: 1.22,
              ),
            ),
            const SizedBox(height: 9),

            // Quoted transcript preview (max 2 lines + highlighted trigger words)
            MobileThreatTranscript(
              text: inc.transcript,
              fontSize: 13.5,
              baseColor: const Color(0xFFD1D5DB),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              quoted: true,
            ),
            const SizedBox(height: 14),

            // Footer: Compact Play Audio on left | Inspect Dossier -> on right
            Row(
              children: [
                Expanded(
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: GestureDetector(
                      onTap: hasAudio
                          ? () => _toggleAudio(inc.id, inc.audioUrl ?? inc.audioFile)
                          : null,
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 7),
                        decoration: BoxDecoration(
                          color: isPlayingThis
                              ? MobileDesignSystem.primaryGreen.withValues(alpha: 0.18)
                              : MobileDesignSystem.bgDark.withValues(alpha: 0.8),
                          borderRadius: BorderRadius.circular(9),
                          border: Border.all(
                            color: isPlayingThis
                                ? MobileDesignSystem.primaryGreen.withValues(alpha: 0.5)
                                : MobileDesignSystem.surfaceBorder,
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              isPlayingThis
                                  ? Icons.pause_rounded
                                  : Icons.play_arrow_rounded,
                              size: 15,
                              color: hasAudio
                                  ? (isPlayingThis
                                      ? MobileDesignSystem.primaryGreenMint
                                      : Colors.white)
                                  : Colors.white38,
                            ),
                            const SizedBox(width: 5),
                            Flexible(
                              child: Text(
                                playLabel,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: MobileDesignSystem.mono(
                                  fontSize: 11,
                                  fontWeight: FontWeight.w700,
                                  color: hasAudio ? Colors.white : Colors.white38,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                GestureDetector(
                  onTap: () => _openIncidentDossier(inc),
                  child: const Text(
                    'View alert →',
                    style: TextStyle(
                      color: Colors.white70,
                      fontSize: 12,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
    );
  }
}

/// Backward-compatible alias for any callers referencing IncidentsScreen.
class IncidentsScreen extends LiveMonitorScreen {
  const IncidentsScreen({
    super.key,
    required super.service,
    super.onOpenPairingModal,
  });
}

/// Bottom Sheet 1 — Incident Dossier
class IncidentDossierSheet extends StatefulWidget {
  final IncidentReport incident;
  final MobileServerService service;

  const IncidentDossierSheet({
    super.key,
    required this.incident,
    required this.service,
  });

  @override
  State<IncidentDossierSheet> createState() => _IncidentDossierSheetState();
}

class _IncidentDossierSheetState extends State<IncidentDossierSheet> {
  static const List<double> _waveformBars = <double>[
    0.26, 0.42, 0.34, 0.72, 0.88, 0.55, 0.94, 0.62,
    0.45, 0.82, 0.96, 0.74, 0.52, 0.86, 0.68, 0.36,
    0.58, 0.44, 0.75, 0.90, 0.48, 0.32, 0.60, 0.38,
    0.28, 0.50, 0.40, 0.30, 0.46, 0.24, 0.36, 0.22,
  ];

  final AudioPlayer _player = AudioPlayer();
  StreamSubscription<PlayerState>? _stateSub;
  StreamSubscription<Duration>? _durSub;
  StreamSubscription<Duration>? _posSub;
  StreamSubscription<void>? _doneSub;

  PlayerState _playerState = PlayerState.stopped;
  Duration _position = Duration.zero;
  Duration _duration = Duration.zero;
  bool _isSavingPhoto = false;
  bool _isExporting = false;

  @override
  void initState() {
    super.initState();
    _duration = _parseDurationString(widget.incident.duration);
    try {
      _stateSub = _player.onPlayerStateChanged.listen((s) {
        if (mounted) setState(() => _playerState = s);
      });
      _durSub = _player.onDurationChanged.listen((d) {
        if (mounted && d > Duration.zero) setState(() => _duration = d);
      });
      _posSub = _player.onPositionChanged.listen((p) {
        if (mounted) setState(() => _position = p);
      });
      _doneSub = _player.onPlayerComplete.listen((_) {
        if (mounted) {
          setState(() {
            _playerState = PlayerState.stopped;
            _position = Duration.zero;
          });
        }
      });
    } catch (_) {}
  }

  @override
  void dispose() {
    _stateSub?.cancel();
    _durSub?.cancel();
    _posSub?.cancel();
    _doneSub?.cancel();
    try {
      _player.stop();
      _player.dispose();
    } catch (_) {}
    super.dispose();
  }

  Duration _parseDurationString(String? raw) {
    if (raw == null || raw.trim().isEmpty) return const Duration(seconds: 9);
    final parts = raw.trim().split(':');
    if (parts.length == 2) {
      final mins = int.tryParse(parts[0]) ?? 0;
      final secs = int.tryParse(parts[1]) ?? 0;
      if (mins > 0 || secs > 0) return Duration(minutes: mins, seconds: secs);
    }
    return const Duration(seconds: 9);
  }

  String _formatDuration(Duration d) {
    final totalSecs = d.inSeconds;
    final mins = (totalSecs ~/ 60).toString().padLeft(2, '0');
    final secs = (totalSecs % 60).toString().padLeft(2, '0');
    return '$mins:$secs';
  }

  Future<void> _toggleSheetAudio() async {
    final inc = widget.incident;
    final rawUrl = inc.audioUrl ?? inc.audioFile;
    if (rawUrl == null || rawUrl.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          backgroundColor: MobileDesignSystem.surface1,
          content: Text('Audio evidence not available on server.'),
        ),
      );
      return;
    }
    final resolved = widget.service.resolveMediaUrl(
      rawUrl,
      fallbackPath: (inc.audioFile != null && inc.audioFile!.isNotEmpty)
          ? '/recordings/audio/${inc.audioFile}'
          : null,
    );

    if (_playerState == PlayerState.playing) {
      await _player.pause();
      return;
    }
    if (_playerState == PlayerState.paused && _position > Duration.zero) {
      await _player.resume();
      return;
    }
    try {
      await _player.stop();
      await _player.play(UrlSource(resolved));
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            backgroundColor: MobileDesignSystem.statusDanger,
            content: Text('Audio playback error: $e'),
          ),
        );
      }
    }
  }

  Future<void> _seekFraction(double fraction) async {
    final clamped = fraction.clamp(0.0, 1.0);
    final totalMs = _duration.inMilliseconds;
    if (totalMs <= 0) return;
    final target = Duration(milliseconds: (totalMs * clamped).round());
    setState(() => _position = target);
    try {
      await _player.seek(target);
    } catch (_) {}
  }

  Future<void> _savePhoto() async {
    if (_isSavingPhoto) return;
    final inc = widget.incident;
    final snapUrl = widget.service.resolveMediaUrl(
      inc.snapshotUrl,
      fallbackPath: (inc.snapshotFile != null && inc.snapshotFile!.isNotEmpty)
          ? '/recordings/snapshots/${inc.snapshotFile}'
          : null,
    );
    if (snapUrl.isEmpty) return;

    final messenger = ScaffoldMessenger.of(context);
    setState(() => _isSavingPhoto = true);

    final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
    try {
      final req = await client.getUrl(Uri.parse(snapUrl)).timeout(const Duration(seconds: 8));
      final res = await req.close().timeout(const Duration(seconds: 10));
      if (res.statusCode != 200) {
        throw HttpException('HTTP ${res.statusCode}');
      }
      final chunks = <int>[];
      await for (final c in res) {
        chunks.addAll(c);
      }
      final bytes = Uint8List.fromList(chunks);
      final filename = inc.snapshotFile ?? 'snap_${inc.id}.jpg';

      String? savedWhere;
      if (Platform.isAndroid) {
        final dynamic result = await _nativeShareChannel.invokeMethod('saveImage', {
          'filename': filename,
          'bytes': bytes,
        });
        savedWhere = result?.toString() ?? 'Pictures/SecureLink';
      } else {
        final dir = Directory('${Directory.systemTemp.path}${Platform.pathSeparator}SecureLinkSnapshots');
        if (!dir.existsSync()) dir.createSync(recursive: true);
        final outFile = File('${dir.path}${Platform.pathSeparator}$filename');
        await outFile.writeAsBytes(bytes, flush: true);
        savedWhere = outFile.path;
      }

      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(
          backgroundColor: MobileDesignSystem.surface1,
          content: Text(
            'Snapshot saved ($savedWhere)',
            style: const TextStyle(color: MobileDesignSystem.primaryGreenMint),
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(
          backgroundColor: MobileDesignSystem.statusDanger,
          content: Text('Failed to save photo: $e'),
        ),
      );
    } finally {
      client.close(force: true);
      if (mounted) setState(() => _isSavingPhoto = false);
    }
  }

  Future<void> _exportIncidentDossier() async {
    if (_isExporting) return;
    setState(() => _isExporting = true);
    final inc = widget.incident;
    final messenger = ScaffoldMessenger.of(context);
    final audioLink = widget.service.resolveMediaUrl(
      inc.audioUrl,
      fallbackPath: (inc.audioFile != null && inc.audioFile!.isNotEmpty)
          ? '/recordings/audio/${inc.audioFile}'
          : null,
    );
    final snapLink = inc.hasSnapshot
        ? widget.service.resolveMediaUrl(
            inc.snapshotUrl,
            fallbackPath: (inc.snapshotFile != null && inc.snapshotFile!.isNotEmpty)
                ? '/recordings/snapshots/${inc.snapshotFile}'
                : null,
          )
        : '';

    final buffer = StringBuffer()
      ..writeln('SECURELINK FORENSIC INCIDENT DOSSIER')
      ..writeln('Event ID: ${inc.id}')
      ..writeln('Pin ID: ${inc.deviceId}')
      ..writeln('Timestamp: ${inc.timestamp}')
      ..writeln('Severity: ${inc.severityLabel} (${inc.threatScore.toStringAsFixed(1)}/10)')
      ..writeln('Category: ${inc.flagType}')
      ..writeln('')
      ..writeln('Forensic Transcript:')
      ..writeln('"${inc.transcript}"')
      ..writeln('');
    if (audioLink.isNotEmpty) {
      buffer.writeln('Audio Evidence: $audioLink');
    }
    if (snapLink.isNotEmpty) {
      buffer.writeln('OV3660 Snapshot: $snapLink');
    }

    final reportText = buffer.toString().trim();
    try {
      bool shared = false;
      if (Platform.isAndroid) {
        try {
          await _nativeShareChannel.invokeMethod('shareText', {
            'subject': 'SecureLink Dossier • ${inc.id} (${inc.severityLabel})',
            'text': reportText,
          });
          shared = true;
        } on MissingPluginException {
          shared = false;
        }
      }
      if (!shared) {
        await Clipboard.setData(ClipboardData(text: reportText));
        if (mounted) {
          messenger.showSnackBar(
            const SnackBar(
              backgroundColor: MobileDesignSystem.surface1,
              content: Text(
                'Incident dossier copied to clipboard.',
                style: TextStyle(color: MobileDesignSystem.primaryGreenMint),
              ),
            ),
          );
        }
      }
    } catch (e) {
      if (mounted) {
        messenger.showSnackBar(
          SnackBar(
            backgroundColor: MobileDesignSystem.statusDanger,
            content: Text('Export failed: $e'),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isExporting = false);
    }
  }

  Future<void> _callEmergencyContact(String phone) async {
    final cleanPhone = phone.trim();
    if (cleanPhone.isEmpty) return;
    final messenger = ScaffoldMessenger.of(context);
    bool dialed = false;
    if (Platform.isAndroid) {
      try {
        await _nativeShareChannel.invokeMethod('dialPhone', {'phone': cleanPhone});
        dialed = true;
      } on MissingPluginException {
        dialed = false;
      } catch (_) {
        dialed = false;
      }
    }
    if (!dialed) {
      await Clipboard.setData(ClipboardData(text: cleanPhone));
      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(
          backgroundColor: MobileDesignSystem.surface1,
          content: Text(
            'Emergency Contact ($cleanPhone) copied — ready to dial.',
            style: const TextStyle(color: MobileDesignSystem.primaryGreenMint),
          ),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final inc = widget.incident;
    final bool plain = widget.service.isPlainLanguageMode;
    final String emergencyPhone =
        widget.service.activeProfile.emergencyPhone.trim();
    final Color sevColor = inc.isDanger
        ? MobileDesignSystem.statusDanger
        : (inc.isThreat ? MobileDesignSystem.statusThreat : MobileDesignSystem.statusWarning);
    final resolvedSnapUrl = widget.service.resolveMediaUrl(
      inc.snapshotUrl,
      fallbackPath: (inc.snapshotFile != null && inc.snapshotFile!.isNotEmpty)
          ? '/recordings/snapshots/${inc.snapshotFile}'
          : null,
    );
    final double progress = (_duration.inMilliseconds > 0)
        ? (_position.inMilliseconds / _duration.inMilliseconds).clamp(0.0, 1.0)
        : 0.0;
    final isPlaying = _playerState == PlayerState.playing;

    return Container(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.of(context).size.height * 0.92,
      ),
      decoration: const BoxDecoration(
        color: MobileDesignSystem.surfaceSheet,
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
        border: Border(top: BorderSide(color: MobileDesignSystem.surfaceBorder)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 10, 20, 20),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 40,
                    height: 4,
                    decoration: BoxDecoration(
                      color: Colors.white24,
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                ),
                const SizedBox(height: 14),

                // Header: EVT-XXXXXX + severity pill + circular x close button
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            inc.id,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: MobileDesignSystem.mono(
                              fontSize: 20,
                              fontWeight: FontWeight.w800,
                              color: Colors.white,
                            ),
                          ),
                          const SizedBox(height: 6),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                            decoration: BoxDecoration(
                              color: sevColor.withValues(alpha: 0.16),
                              borderRadius: BorderRadius.circular(20),
                              border: Border.all(color: sevColor.withValues(alpha: 0.45)),
                            ),
                            child: Text(
                              '${inc.severityLabel} • ${inc.threatScore.toStringAsFixed(1)}/10',
                              style: MobileDesignSystem.mono(
                                fontSize: 11,
                                fontWeight: FontWeight.w800,
                                color: sevColor,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    GestureDetector(
                      onTap: () => Navigator.pop(context),
                      child: Container(
                        width: 36,
                        height: 36,
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: 0.08),
                          shape: BoxShape.circle,
                          border: Border.all(color: MobileDesignSystem.surfaceBorder),
                        ),
                        child: const Icon(Icons.close_rounded, color: Colors.white70, size: 18),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 18),

                // OV3660 Camera Evidence
                if (inc.hasSnapshot && resolvedSnapUrl.isNotEmpty) ...[
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Masked photo',
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 13.5,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      Text(
                        '01 PHOTO',
                        style: MobileDesignSystem.mono(
                          fontSize: 10.5,
                          color: Colors.white54,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(12),
                    child: AspectRatio(
                      aspectRatio: 16 / 9,
                      child: Stack(
                        fit: StackFit.expand,
                        children: [
                          Container(
                            color: MobileDesignSystem.bgDark,
                            child: Image.network(
                              resolvedSnapUrl,
                              fit: BoxFit.cover,
                              loadingBuilder: (context, child, progress) {
                                if (progress == null) return child;
                                return const Center(
                                  child: CircularProgressIndicator(
                                    color: MobileDesignSystem.statusDanger,
                                    strokeWidth: 2,
                                  ),
                                );
                              },
                              errorBuilder: (context, error, stack) => Center(
                                child: Column(
                                  mainAxisAlignment: MainAxisAlignment.center,
                                  children: [
                                    Icon(
                                      Icons.videocam_off_outlined,
                                      color: Colors.white.withValues(alpha: 0.4),
                                      size: 28,
                                    ),
                                    const SizedBox(height: 6),
                                    Text(
                                      'Snapshot unavailable on current host',
                                      style: MobileDesignSystem.mono(
                                        fontSize: 11,
                                        color: Colors.white54,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                          Positioned(
                            top: 8,
                            left: 8,
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                              decoration: BoxDecoration(
                                color: Colors.black.withValues(alpha: 0.65),
                                borderRadius: BorderRadius.circular(6),
                                border: Border.all(color: Colors.white12),
                              ),
                              child: Text(
                                'OV3660 • ${inc.fullTime}',
                                style: MobileDesignSystem.mono(
                                  fontSize: 10,
                                  fontWeight: FontWeight.w700,
                                  color: Colors.white,
                                ),
                              ),
                            ),
                          ),
                          Positioned(
                            bottom: 8,
                            right: 8,
                            child: GestureDetector(
                              onTap: _isSavingPhoto ? null : _savePhoto,
                              child: Container(
                                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                                decoration: BoxDecoration(
                                  color: Colors.black.withValues(alpha: 0.72),
                                  borderRadius: BorderRadius.circular(9),
                                  border: Border.all(color: Colors.white24),
                                ),
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    if (_isSavingPhoto)
                                      const SizedBox(
                                        width: 12,
                                        height: 12,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 1.8,
                                          color: Colors.white,
                                        ),
                                      )
                                    else
                                      const Icon(
                                        Icons.download_rounded,
                                        size: 14,
                                        color: Colors.white,
                                      ),
                                    const SizedBox(width: 6),
                                    const Text(
                                      'Save masked photo',
                                      style: TextStyle(
                                        color: Colors.white,
                                        fontSize: 11.5,
                                        fontWeight: FontWeight.w700,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ] else ...[
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                    decoration: BoxDecoration(
                      color: MobileDesignSystem.surface1,
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: MobileDesignSystem.surfaceBorder),
                    ),
                    child: const Row(
                      children: [
                        Icon(
                          Icons.videocam_off_outlined,
                          size: 16,
                          color: Colors.white54,
                        ),
                        SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            'No photo attached to this alert.',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(color: Colors.white60, fontSize: 11.5),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 16),

                // Forensic Transcript Card
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: MobileDesignSystem.surface1,
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(color: MobileDesignSystem.surfaceBorder),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              'Transcript',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: MobileDesignSystem.mono(
                                fontSize: 10.5,
                                color: Colors.white54,
                                letterSpacing: 0.5,
                              ),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Text(
                            'TAG / EN',
                            style: MobileDesignSystem.mono(
                              fontSize: 10.5,
                              color: Colors.white38,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 10),
                      MobileThreatTranscript(
                        text: inc.transcript,
                        fontSize: 14.5,
                        baseColor: Colors.white,
                        quoted: true,
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),

                // Acoustic Evidence Player
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: MobileDesignSystem.surface1,
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(color: MobileDesignSystem.surfaceBorder),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  'Audio masked for privacy',
                                  style: MobileDesignSystem.mono(
                                    fontSize: 10.5,
                                    color: Colors.white70,
                                  ),
                                ),
                                if (!plain)
                                  Text(
                                    '16kHz PCM • SPEEX VAD',
                                    style: MobileDesignSystem.mono(
                                      fontSize: 10.5,
                                      color: Colors.white54,
                                    ),
                                  ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 8),
                          const Icon(
                            Icons.graphic_eq_rounded,
                            size: 16,
                            color: Colors.white38,
                          ),
                        ],
                      ),
                      const SizedBox(height: 12),
                      Row(
                        children: [
                          GestureDetector(
                            onTap: _toggleSheetAudio,
                            child: Container(
                              width: 44,
                              height: 44,
                              decoration: const BoxDecoration(
                                color: MobileDesignSystem.primaryGreen,
                                shape: BoxShape.circle,
                              ),
                              child: Icon(
                                isPlaying
                                    ? Icons.pause_rounded
                                    : Icons.play_arrow_rounded,
                                color: const Color(0xFF071511),
                                size: 24,
                              ),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: LayoutBuilder(
                              builder: (context, constraints) {
                                final width = constraints.maxWidth;
                                return GestureDetector(
                                  behavior: HitTestBehavior.opaque,
                                  onTapDown: (details) => _seekFraction(
                                    details.localPosition.dx / (width > 0 ? width : 1),
                                  ),
                                  onHorizontalDragUpdate: (details) => _seekFraction(
                                    details.localPosition.dx / (width > 0 ? width : 1),
                                  ),
                                  child: SizedBox(
                                    height: 40,
                                    child: Row(
                                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                      crossAxisAlignment: CrossAxisAlignment.center,
                                      children: List.generate(_waveformBars.length, (i) {
                                        final barFrac = i / _waveformBars.length;
                                        final active = barFrac <= progress;
                                        return Container(
                                          width: 3,
                                          height: 8 + (_waveformBars[i] * 28),
                                          decoration: BoxDecoration(
                                            color: active
                                                ? MobileDesignSystem.primaryGreen
                                                : Colors.white24,
                                            borderRadius: BorderRadius.circular(2),
                                          ),
                                        );
                                      }),
                                    ),
                                  ),
                                );
                              },
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          Expanded(
                            child: Text(
                              'Audio recording',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: MobileDesignSystem.mono(
                                fontSize: 10,
                                color: Colors.white38,
                                letterSpacing: 0.5,
                              ),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Text(
                            '${_formatDuration(_position)} / ${_formatDuration(_duration)}',
                            style: MobileDesignSystem.mono(
                              fontSize: 11,
                              color: Colors.white70,
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 16),

                if (inc.isDanger && emergencyPhone.isNotEmpty) ...[
                  SizedBox(
                    width: double.infinity,
                    height: 46,
                    child: OutlinedButton.icon(
                      onPressed: () => _callEmergencyContact(emergencyPhone),
                      icon: const Icon(
                        Icons.call_rounded,
                        size: 18,
                        color: Color(0xFFFCA5A5),
                      ),
                      label: Text(
                        'Call Emergency Contact • $emergencyPhone',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: Color(0xFFFCA5A5),
                          fontSize: 13.5,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      style: OutlinedButton.styleFrom(
                        backgroundColor:
                            MobileDesignSystem.statusDanger.withValues(alpha: 0.14),
                        side: BorderSide(
                          color: MobileDesignSystem.statusDanger
                              .withValues(alpha: 0.55),
                        ),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 10),
                ],

                // Footer CTA — Export Incident Dossier (48px emerald button)
                SizedBox(
                  width: double.infinity,
                  height: 48,
                  child: ElevatedButton.icon(
                    onPressed: _isExporting ? null : _exportIncidentDossier,
                    icon: const Icon(
                      Icons.ios_share_rounded,
                      size: 18,
                      color: Color(0xFF071511),
                    ),
                    label: const Text(
                      'Export incident report',
                      style: TextStyle(
                        color: Color(0xFF071511),
                        fontSize: 14,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: MobileDesignSystem.primaryGreen,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(14),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
