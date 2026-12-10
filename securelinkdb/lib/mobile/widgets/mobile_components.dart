import 'dart:io';
import 'dart:math' as math;
import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../services/ble_provisioning_service.dart';
import 'wireless_pin_enrollment.dart';
import '../models/device_model.dart';
import '../services/mobile_server_service.dart';
import 'pair_mobile_modal.dart';

class MobileDesignSystem {
  // SecureLink phthalo glass palette
  static const Color bgDark = Color(0xFF071511); // Deep phthalo background
  static const Color surface1 = Color(0xFF11251F); // Primary glass surface
  static const Color surfaceSheet = Color(0xFF142B23); // Bottom sheet surface
  static const Color surface2 = Color(0xFF19342A);
  static const Color surfaceBorder = Color(0x14FFFFFF); // 8% white subtle border
  static const Color surfaceGradTop = Color(0xFF142C24);
  static const Color surfaceGradBottom = Color(0xFF0E201A);
  static const Color filterTrackBg = Color(0xFF0A1A15);
  static const Color activePillBg = Color(0xFF9CEFD8);
  static const Color ctaDarkTop = Color(0xFF19382E);
  static const Color ctaDarkBottom = Color(0xFF112820);
  static const Color amberDark = Color(0xFFD97706);
  static const Color navBarBg = Color(0xFF10241D);

  // Accents & Severity Tokens
  static const Color primaryGreen = Color(0xFF10B981); // Emerald
  static const Color primaryGreenBright = Color(0xFF10B981);
  static const Color primaryGreenMint = Color(0xFF55E2C0);
  static const Color primaryGreenSoft = Color(0xFF55E2C0);
  static const Color deepGreenGlow = Color(0xFF064E3B);
  static const Color warmAmber = Color(0xFFF59E0B);

  static const Color accentMint = Color(0xFF55E2C0);
  static const Color accentCyan = Color(0xFF55E2C0);
  static const Color accentIndigo = Color(0xFF7F6CFF);
  static const Color statusWarning = Color(0xFFEAB308); // Gold
  static const Color statusThreat = Color(0xFFF97316); // Tactical Orange
  static const Color statusDanger = Color(0xFFEF4444); // Crimson

  static TextStyle mono({
    double fontSize = 12,
    FontWeight fontWeight = FontWeight.w600,
    Color color = Colors.white,
    double? letterSpacing,
  }) {
    return TextStyle(
      fontFamily: 'JetBrains Mono',
      fontFamilyFallback: const ['monospace', 'Consolas', 'RobotoMono'],
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      letterSpacing: letterSpacing,
    );
  }
}

class MobileSecureLinkLogo extends StatelessWidget {
  final double size;
  final BoxFit fit;

  const MobileSecureLinkLogo({
    super.key,
    this.size = 28,
    this.fit = BoxFit.contain,
  });

  @override
  Widget build(BuildContext context) {
    return Image.asset(
      'Securelinklogo.png',
      width: size,
      height: size,
      fit: fit,
      errorBuilder: (context, error, stackTrace) {
        final f1 = File('assets/Securelinklogo.png');
        if (f1.existsSync()) {
          return Image.file(f1, width: size, height: size, fit: fit);
        }
        final f2 = File('Securelinklogo.png');
        if (f2.existsSync()) {
          return Image.file(f2, width: size, height: size, fit: fit);
        }
        return Icon(Icons.shield_rounded, size: size, color: Colors.white);
      },
    );
  }
}

class MobileThreatTranscript extends StatelessWidget {
  final String text;
  final double fontSize;
  final FontWeight fontWeight;
  final Color baseColor;
  final int? maxLines;
  final TextOverflow overflow;
  final bool quoted;

  const MobileThreatTranscript({
    super.key,
    required this.text,
    this.fontSize = 13.5,
    this.fontWeight = FontWeight.w500,
    this.baseColor = const Color(0xFFE5E7EB),
    this.maxLines,
    this.overflow = TextOverflow.clip,
    this.quoted = false,
  });

  static const hardThreats = {
    'papatayin', 'papatay', 'patayin', 'tapatayin', 'ipapatay', 'pinatay', 'mamatay', 'mapatay',
    'katayin', 'kakatayin',
    'bugbugin', 'bubugbugin', 'binugbog', 'bugbugan', 'mabugbog',
    'sasapakin', 'sapakin', 'sinapak', 'sapakan', 'masapak',
    'suntukin', 'susuntukin', 'susutokin', 'sinuntok', 'suntukan', 'masuntok',
    'tadyakan', 'tatadyakan', 'tinadyakan', 'matadyakan',
    'sasampalin', 'sampalin', 'masampal',
    'upakan', 'uupakan', 'inupakan',
    'saksakin', 'sasaksakin', 'sinaksak',
    'barilin', 'babarilin', 'binaril',
    'gulpihin', 'gugulpihin', 'ginulpi',
    'abangan', 'aabangan', 'binabantaan', 'tumba', 'tumbahin', 'hiwain', 'masaktan', 'resbak', 'resbakan', 'yari',
    'kill', 'punch', 'attack', 'stab', 'murder', 'hurt', 'shoot', 'die', 'karmahin', 'karma'
  };

  static const hardExtort = {
    'pera', 'bayad', 'ambag', 'ilabas', 'akin', 'amin', 'bigyan', 'palamunin', 'baon', 'bawn', 'allowance', 'barya', 'holdap', 'snatch'
  };

  static const hardHarass = {
    // Bullying & ableist/psychological slurs
    'mongoloid', 'mongol', 'abnoy', 'autistic', 'retard', 'retarded',
    'sintosinto', 'sayad', 'baliw', 'lukaluka', 'buang', 'timang', 'kulangkulang',
    'siraulo', 'unggoy', 'aswang', 'engot',
    // Body-shaming & appearance bullying
    'tabatoy', 'baboy', 'balyena', 'tingting', 'kalansay', 'ngongo', 'ngiwi',
    'panget', 'pangit', 'chaka', 'dugyot', 'mabaho', 'baho',
    // Social degradation & poverty insults
    'squatter', 'skwater', 'isquatter', 'pulubi', 'hampaslupa', 'pataygutom',
    'alipin', 'palamunin', 'pabigat', 'salot', 'patapon', 'basura', 'walangkwenta', 'ampaw',
    // Slut-shaming & gender/homophobic insults
    'bakla', 'bading', 'bayot', 'tibo', 'pokpok', 'malandi', 'kiri', 'higad', 'hitad', 'puday', 'bastos',
    // Profanities & verbal abuse
    'gago', 'gagong', 'gaga', 'tarantado', 'tarantada', 'ulol', 'tangina', 'tanginamo', 'putangina', 'putanginamoka', 'puta',
    'pakshet', 'pakyu', 'kupal', 'leche', 'letse', 'bwisit', 'bwiset',
    'hayop', 'hayup', 'walanghiya', 'hiya', 'mahiya', 'mahihiya', 'taragis', 'hudas', 'inutil',
    'bobo', 'bobong', 'tanga', 'tangang', 'ungas', 'punyeta', 'lintik', 'demonyo', 'kingina', 'pota', 'yawa', 'kuwenta', 'kwenta',
    // English slurs & abuse
    'fuck', 'fucking', 'shit', 'bitch', 'asshole', 'bastard', 'cunt', 'idiot', 'stupid', 'loser', 'trash', 'motherfucker', 'hate'
  };

  @override
  Widget build(BuildContext context) {
    final display = text.trim();
    final words = display.split(RegExp(r'\s+'));
    final spans = <InlineSpan>[];
    final baseStyle = TextStyle(
      color: baseColor,
      fontSize: fontSize,
      fontWeight: fontWeight,
      height: 1.42,
    );

    if (quoted) {
      spans.add(TextSpan(text: '“', style: baseStyle));
    }

    for (int i = 0; i < words.length; i++) {
      final word = words[i];
      if (word.isEmpty) continue;
      final clean = word.toLowerCase().replaceAll(RegExp(r'[^a-zA-Z0-9ñÑ]'), '');
      final isLast = i == words.length - 1;

      Color? bgColor;
      Color? fgColor;
      Color? borderColor;
      if (hardThreats.contains(clean)) {
        bgColor = MobileDesignSystem.statusDanger.withValues(alpha: 0.22);
        fgColor = const Color(0xFFFCA5A5);
        borderColor = MobileDesignSystem.statusDanger.withValues(alpha: 0.45);
      } else if (hardExtort.contains(clean) || hardHarass.contains(clean)) {
        bgColor = MobileDesignSystem.statusThreat.withValues(alpha: 0.22);
        fgColor = const Color(0xFFFDBA74);
        borderColor = MobileDesignSystem.statusThreat.withValues(alpha: 0.45);
      }

      if (bgColor != null && fgColor != null && borderColor != null) {
        spans.add(
          WidgetSpan(
            alignment: PlaceholderAlignment.middle,
            child: Container(
              margin: const EdgeInsets.symmetric(horizontal: 1, vertical: 1),
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1.5),
              decoration: BoxDecoration(
                color: bgColor,
                borderRadius: BorderRadius.circular(6),
                border: Border.all(color: borderColor, width: 0.8),
              ),
              child: Text(
                word,
                style: TextStyle(
                  color: fgColor,
                  fontSize: fontSize * 0.94,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ),
        );
        if (!isLast) spans.add(TextSpan(text: ' ', style: baseStyle));
      } else {
        spans.add(
          TextSpan(
            text: isLast ? word : '$word ',
            style: baseStyle,
          ),
        );
      }
    }

    if (quoted) {
      spans.add(TextSpan(text: '”', style: baseStyle));
    }

    return RichText(
      maxLines: maxLines,
      overflow: overflow,
      text: TextSpan(children: spans, style: baseStyle),
    );
  }
}

class MobileGlassCard extends StatelessWidget {
  final Widget child;
  final double radius;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry? margin;
  final Color? backgroundColor;
  final Border? border;
  final VoidCallback? onTap;

  const MobileGlassCard({
    super.key,
    required this.child,
    this.radius = 20,
    this.padding = const EdgeInsets.all(16),
    this.margin,
    this.backgroundColor,
    this.border,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    Widget card = Container(
      margin: margin,
      decoration: BoxDecoration(
        color: backgroundColor ?? MobileDesignSystem.surface1.withValues(alpha: 0.90),
        borderRadius: BorderRadius.circular(radius),
        border: border ??
            Border.all(
              color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.22),
              width: 1,
            ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.50),
            blurRadius: 22,
            offset: const Offset(0, 8),
          ),
          BoxShadow(
            color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.05),
            blurRadius: 14,
            spreadRadius: 1,
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(radius),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 16, sigmaY: 16),
          child: Padding(
            padding: padding,
            child: child,
          ),
        ),
      ),
    );

    if (onTap != null) {
      return Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(radius),
          onTap: onTap,
          child: card,
        ),
      );
    }
    return card;
  }
}

/// Atmospheric Deep Obsidian backdrop with top radial ambient glow and a 4% `+` crosshair grid.
class TacticalBackdrop extends StatelessWidget {
  final Color glowColor;
  final double gridSpacing;

  const TacticalBackdrop({
    super.key,
    required this.glowColor,
    this.gridSpacing = 28.0,
  });

  @override
  Widget build(BuildContext context) {
    return CustomPaint(
      painter: _TacticalBackdropPainter(
        glowColor: glowColor,
        gridSpacing: gridSpacing,
      ),
      child: const SizedBox.expand(),
    );
  }
}

class _TacticalBackdropPainter extends CustomPainter {
  final Color glowColor;
  final double gridSpacing;

  const _TacticalBackdropPainter({
    required this.glowColor,
    required this.gridSpacing,
  });

  @override
  void paint(Canvas canvas, Size size) {
    final fullRect = Offset.zero & size;

    // 1. Deep Obsidian base
    canvas.drawRect(
      fullRect,
      Paint()..color = MobileDesignSystem.bgDark,
    );

    // 2. Subtle radial ambient glow at top
    final glowCenter = Offset(size.width * 0.5, -size.height * 0.04);
    final glowRadius = math.max(size.width * 0.95, 260.0);
    final glowPaint = Paint()
      ..shader = RadialGradient(
        center: Alignment.center,
        radius: 1.0,
        colors: [
          glowColor.withValues(alpha: 0.16),
          glowColor.withValues(alpha: 0.05),
          Colors.transparent,
        ],
        stops: const [0.0, 0.48, 1.0],
      ).createShader(Rect.fromCircle(center: glowCenter, radius: glowRadius));
    canvas.drawRect(fullRect, glowPaint);

    // 3. Faint 4% tactical `+` crosshair grid
    final gridPaint = Paint()
      ..color = MobileDesignSystem.accentMint.withValues(alpha: 0.018)
      ..strokeWidth = 1.0
      ..strokeCap = StrokeCap.square;

    const double arm = 3.0;
    final double step = gridSpacing > 8 ? gridSpacing : 28.0;
    for (double y = step * 0.5; y < size.height; y += step) {
      for (double x = step * 0.5; x < size.width; x += step) {
        canvas.drawLine(Offset(x - arm, y), Offset(x + arm, y), gridPaint);
        canvas.drawLine(Offset(x, y - arm), Offset(x, y + arm), gridPaint);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _TacticalBackdropPainter oldDelegate) {
    return oldDelegate.glowColor != glowColor ||
        oldDelegate.gridSpacing != gridSpacing;
  }
}

/// Top-lit glass container with vertical surface gradient (#161B26 -> #10141D),
/// top-lit 1px border gradient, optional 3px severity accent bar + top-left radial tint.
class TopLitGlassCard extends StatelessWidget {
  final Widget child;
  final double radius;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry? margin;
  final Color? accentColor;
  final Color? borderTint;
  final VoidCallback? onTap;
  final bool showElevationShadow;

  const TopLitGlassCard({
    super.key,
    required this.child,
    this.radius = 16,
    this.padding = const EdgeInsets.all(16),
    this.margin,
    this.accentColor,
    this.borderTint,
    this.onTap,
    this.showElevationShadow = true,
  });

  @override
  Widget build(BuildContext context) {
    final borderColors = borderTint != null
        ? [
            borderTint!.withValues(alpha: 0.42),
            Colors.white.withValues(alpha: 0.05),
          ]
        : [
            Colors.white.withValues(alpha: 0.16),
            Colors.white.withValues(alpha: 0.04),
          ];

    Widget innerContent = Padding(
      padding: padding,
      child: child,
    );

    if (onTap != null) {
      innerContent = Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(radius - 1),
          child: innerContent,
        ),
      );
    }

    return Container(
      margin: margin,
      padding: const EdgeInsets.all(1.0),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(radius),
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: borderColors,
        ),
        boxShadow: showElevationShadow
            ? [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.42),
                  blurRadius: 20,
                  offset: const Offset(0, 10),
                ),
              ]
            : null,
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(radius - 1),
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
          child: Stack(
            children: [
              if (accentColor != null) ...[
                Positioned.fill(
                  child: IgnorePointer(
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        gradient: RadialGradient(
                          center: Alignment.topLeft,
                          radius: 1.15,
                          colors: [
                            accentColor!.withValues(alpha: 0.13),
                            accentColor!.withValues(alpha: 0.03),
                            Colors.transparent,
                          ],
                          stops: const [0.0, 0.45, 1.0],
                        ),
                      ),
                    ),
                  ),
                ),
                Positioned(
                  left: 0,
                  top: 0,
                  bottom: 0,
                  width: 3,
                  child: Container(color: accentColor),
                ),
              ],
              innerContent,
            ],
          ),
        ),
      ),
    );
  }
}

enum AcousticWaveformState { listening, muted, offline }

/// Sleek 12-bar live acoustic telemetry waveform indicator for the Hero Pin header.
class MiniAcousticWaveform extends StatefulWidget {
  final AcousticWaveformState state;

  const MiniAcousticWaveform({
    super.key,
    required this.state,
  });

  @override
  State<MiniAcousticWaveform> createState() => _MiniAcousticWaveformState();
}

class _MiniAcousticWaveformState extends State<MiniAcousticWaveform>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;

  static const int _barCount = 12;
  static const List<double> _baseProfile = [
    0.34, 0.56, 0.80, 0.48, 0.94, 0.66, 0.88, 0.52, 0.76, 0.44, 0.62, 0.36,
  ];

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1400),
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncAnimation();
  }

  @override
  void didUpdateWidget(covariant MiniAcousticWaveform oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.state != widget.state) {
      _syncAnimation();
    }
  }

  void _syncAnimation() {
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    if (widget.state == AcousticWaveformState.listening && !reduceMotion) {
      if (!_controller.isAnimating) {
        _controller.repeat();
      }
    } else {
      if (_controller.isAnimating) {
        _controller.stop();
      }
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final Color barColor;
    switch (widget.state) {
      case AcousticWaveformState.listening:
        barColor = MobileDesignSystem.primaryGreenMint;
      case AcousticWaveformState.muted:
        barColor = MobileDesignSystem.warmAmber.withValues(alpha: 0.78);
      case AcousticWaveformState.offline:
        barColor = const Color(0xFF475569).withValues(alpha: 0.65);
    }

    return SizedBox(
      height: 22,
      child: AnimatedBuilder(
        animation: _controller,
        builder: (context, _) {
          final t = _controller.value * 2 * math.pi;
          return Row(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: List.generate(_barCount, (index) {
              final double barHeight;
              if (widget.state == AcousticWaveformState.listening) {
                final wave = 0.5 + 0.5 * math.sin(t + index * 0.62);
                final secondary =
                    0.5 + 0.5 * math.cos(t * 2.0 + index * 0.38);
                final amp = (0.35 + 0.65 * (0.68 * wave + 0.32 * secondary)) *
                    _baseProfile[index];
                barHeight = 4.0 + amp * 16.0;
              } else if (widget.state == AcousticWaveformState.muted) {
                barHeight = 3.5;
              } else {
                barHeight = 3.0;
              }

              return Padding(
                padding: EdgeInsets.only(right: index == _barCount - 1 ? 0 : 2.2),
                child: Container(
                  width: 2.2,
                  height: barHeight.clamp(3.0, 20.0),
                  decoration: BoxDecoration(
                    color: widget.state == AcousticWaveformState.listening
                        ? barColor.withValues(
                            alpha: 0.55 + 0.45 * _baseProfile[index],
                          )
                        : barColor,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              );
            }),
          );
        },
      ),
    );
  }
}

/// Sculpted dark-glass secondary action pill button with top-lit border & InkWell feedback.
class SculptedDarkGlassButton extends StatelessWidget {
  final String label;
  final IconData icon;
  final VoidCallback? onTap;
  final bool isLoading;
  final double height;

  const SculptedDarkGlassButton({
    super.key,
    required this.label,
    required this.icon,
    this.onTap,
    this.isLoading = false,
    this.height = 44,
  });

  @override
  Widget build(BuildContext context) {
    final bool enabled = onTap != null && !isLoading;

    return Container(
      height: height,
      padding: const EdgeInsets.all(1.0),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [
            Colors.white.withValues(alpha: enabled ? 0.14 : 0.08),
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
              onTap: enabled ? onTap : null,
              borderRadius: BorderRadius.circular(11),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    if (isLoading)
                      const SizedBox(
                        width: 13,
                        height: 13,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: Colors.white70,
                        ),
                      )
                    else
                      Icon(
                        icon,
                        size: 14,
                        color: enabled ? Colors.white70 : Colors.white38,
                      ),
                    const SizedBox(width: 6),
                    Flexible(
                      child: Text(
                        label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 12.5,
                          fontWeight: FontWeight.w700,
                          color: enabled ? Colors.white : Colors.white54,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class MobileStatusPill extends StatelessWidget {
  final bool online;
  final String state;

  const MobileStatusPill({
    super.key,
    required this.online,
    required this.state,
  });

  @override
  Widget build(BuildContext context) {
    final upper = state.toUpperCase();
    final Color color;
    if (!online) {
      color = const Color(0xFF6B7280);
    } else if (upper.contains('MUTED')) {
      color = const Color(0xFFFF5E72);
    } else if (upper.contains('STREAMING')) {
      color = MobileDesignSystem.primaryGreenMint;
    } else if (upper.contains('ANALYZING') || upper.contains('WHISPER')) {
      color = MobileDesignSystem.accentIndigo;
    } else {
      color = MobileDesignSystem.primaryGreen;
    }

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(30),
        border: Border.all(color: color.withValues(alpha: 0.38), width: 1),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 7,
            height: 7,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color,
              boxShadow: online
                  ? [
                      BoxShadow(
                        color: color.withValues(alpha: 0.8),
                        blurRadius: 6,
                        spreadRadius: 1.5,
                      )
                    ]
                  : null,
            ),
          ),
          const SizedBox(width: 6),
          Text(
            !online ? 'OFFLINE' : state,
            style: TextStyle(
              fontSize: 10,
              fontWeight: FontWeight.w800,
              letterSpacing: 0.6,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

class MobileBatteryMeter extends StatelessWidget {
  final int battery;
  final String estRuntime;
  final bool showEstRuntime;
  final double height;

  const MobileBatteryMeter({
    super.key,
    required this.battery,
    required this.estRuntime,
    this.showEstRuntime = true,
    this.height = 6,
  });

  Color get _color {
    if (battery < 0) return const Color(0xFF9CA3AF);
    if (battery <= 15) return MobileDesignSystem.statusDanger;
    if (battery <= 25) return const Color(0xFFFF5E72);
    if (battery <= 45) return MobileDesignSystem.statusWarning;
    return MobileDesignSystem.primaryGreen;
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Row(
              children: [
                Icon(
                  battery < 0
                      ? Icons.battery_unknown_rounded
                      : (battery <= 20
                          ? Icons.battery_alert_rounded
                          : Icons.battery_charging_full_rounded),
                  size: 15,
                  color: _color,
                ),
                const SizedBox(width: 5),
                Text(
                  battery >= 0 ? '$battery%' : '--',
                  style: TextStyle(
                    color: _color,
                    fontSize: 13.5,
                    fontWeight: FontWeight.w900,
                    letterSpacing: -0.2,
                  ),
                ),
              ],
            ),
            if (showEstRuntime)
              Text(
                battery >= 0 ? estRuntime : 'Telemetry Pending',
                style: TextStyle(
                  color: Colors.white.withValues(alpha: 0.65),
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
          ],
        ),
        const SizedBox(height: 7),
        ClipRRect(
          borderRadius: BorderRadius.circular(10),
          child: Stack(
            children: [
              Container(
                height: height,
                width: double.infinity,
                color: Colors.white.withValues(alpha: 0.06),
              ),
              FractionallySizedBox(
                widthFactor: battery >= 0 ? ((battery.clamp(0, 100)) / 100.0) : 0.0,
                child: Container(
                  height: height,
                  decoration: BoxDecoration(
                    color: _color,
                    borderRadius: BorderRadius.circular(10),
                    boxShadow: battery >= 0 ? [
                      BoxShadow(
                        color: _color.withValues(alpha: 0.6),
                        blurRadius: 8,
                      ),
                    ] : null,
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class RadarScannerWidget extends StatefulWidget {
  final double size;
  const RadarScannerWidget({super.key, this.size = 110});

  @override
  State<RadarScannerWidget> createState() => _RadarScannerWidgetState();
}

class _RadarScannerWidgetState extends State<RadarScannerWidget>
    with SingleTickerProviderStateMixin {
  late AnimationController _anim;

  @override
  void initState() {
    super.initState();
    _anim = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 2400),
    )..repeat();
  }

  @override
  void dispose() {
    _anim.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _anim,
      builder: (context, child) {
        return SizedBox(
          width: widget.size,
          height: widget.size,
          child: Stack(
            alignment: Alignment.center,
            children: [
              // Outer pulse ring
              Transform.scale(
                scale: 0.4 + (_anim.value * 0.6),
                child: Container(
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: MobileDesignSystem.primaryGreen
                          .withValues(alpha: (1.0 - _anim.value) * 0.5),
                      width: 1.5,
                    ),
                  ),
                ),
              ),
              // Secondary ring
              Transform.scale(
                scale: 0.2 + (((_anim.value + 0.5) % 1.0) * 0.6),
                child: Container(
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: MobileDesignSystem.primaryGreenMint.withValues(
                          alpha: (1.0 - ((_anim.value + 0.5) % 1.0)) * 0.4),
                      width: 1.2,
                    ),
                  ),
                ),
              ),
              // Center glow hub
              Container(
                width: 52,
                height: 52,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.16),
                  border: Border.all(
                    color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.45),
                    width: 1.8,
                  ),
                  boxShadow: [
                    BoxShadow(
                      color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25),
                      blurRadius: 16,
                      spreadRadius: 2,
                    ),
                  ],
                ),
                child: const Icon(
                  Icons.sensors_rounded,
                  color: MobileDesignSystem.primaryGreenMint,
                  size: 26,
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class ServerHostModal extends StatefulWidget {
  final MobileServerService service;
  const ServerHostModal({super.key, required this.service});

  @override
  State<ServerHostModal> createState() => _ServerHostModalState();
}

class _ServerHostModalState extends State<ServerHostModal> {
  late TextEditingController _hostCtrl;
  late TextEditingController _portCtrl;
  late TextEditingController _tunnelCtrl;
  late bool _useTunnel;
  bool _isFetchingTunnel = false;

  @override
  void initState() {
    super.initState();
    _hostCtrl = TextEditingController(text: widget.service.host);
    _portCtrl = TextEditingController(text: widget.service.port.toString());
    final initialTunnel = widget.service.cloudTunnelUrl.isNotEmpty
        ? widget.service.cloudTunnelUrl
        : '';
    _tunnelCtrl = TextEditingController(text: initialTunnel);
    _useTunnel = widget.service.useCloudTunnel;

    WidgetsBinding.instance.addPostFrameCallback((_) {
      _autoFetchTunnel(notify: false);
    });
  }

  Future<void> _autoFetchTunnel({bool notify = true}) async {
    if (_isFetchingTunnel) return;
    setState(() => _isFetchingTunnel = true);
    try {
      final fetched = await widget.service.fetchCloudTunnel();
      if (mounted) {
        if (fetched != null && fetched.isNotEmpty) {
          setState(() {
            _tunnelCtrl.text = fetched;
          });
          if (notify) {
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(
                backgroundColor: const Color(0xFF0C1D17),
                content: Text(
                  'Auto-detected active tunnel: $fetched',
                  style: const TextStyle(color: MobileDesignSystem.primaryGreenMint),
                ),
                duration: const Duration(seconds: 2),
              ),
            );
          }
        } else if (_tunnelCtrl.text.isEmpty && widget.service.cloudTunnelUrl.isNotEmpty) {
          setState(() {
            _tunnelCtrl.text = widget.service.cloudTunnelUrl;
          });
        }
      }
    } catch (_) {
    } finally {
      if (mounted) {
        setState(() => _isFetchingTunnel = false);
      }
    }
  }

  @override
  void dispose() {
    _hostCtrl.dispose();
    _portCtrl.dispose();
    _tunnelCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
        top: 24,
        left: 20,
        right: 20,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(9),
                      decoration: BoxDecoration(
                        color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.18),
                        shape: BoxShape.circle,
                      ),
                      child: const Icon(
                        Icons.hub_rounded,
                        color: MobileDesignSystem.primaryGreenMint,
                        size: 20,
                      ),
                    ),
                    const SizedBox(width: 12),
                    const Text(
                      'AI Server Connection',
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w800,
                        color: Colors.white,
                      ),
                    ),
                  ],
                ),
                IconButton(
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(Icons.close_rounded, color: Colors.white60),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              'Central System is the primary station running AI inference. Mobile companions sync to receive real-time telemetry and safety alerts.',
              style: TextStyle(
                color: Colors.white.withValues(alpha: 0.6),
                fontSize: 12.5,
              ),
            ),
            const SizedBox(height: 14),

            // Quick QR Pairing Action Card
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                gradient: const LinearGradient(
                  colors: [Color(0xFF0F2B20), Color(0xFF0A1813)],
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                ),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.45)),
              ),
              child: Row(
                children: [
                  Container(
                    width: 38,
                    height: 38,
                    decoration: BoxDecoration(
                      color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(Icons.qr_code_scanner_rounded, color: MobileDesignSystem.primaryGreenMint, size: 22),
                  ),
                  const SizedBox(width: 12),
                  const Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Instant QR Code Pairing',
                          style: TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w800),
                        ),
                        SizedBox(height: 2),
                        Text(
                          'Scan the dashboard QR code to auto-provision credentials',
                          style: TextStyle(color: Colors.white70, fontSize: 10),
                        ),
                      ],
                    ),
                  ),
                  ElevatedButton(
                    onPressed: () {
                      Navigator.pop(context);
                      showModalBottomSheet(
                        context: context,
                        isScrollControlled: true,
                        backgroundColor: const Color(0xFF0C1D17),
                        shape: const RoundedRectangleBorder(
                          borderRadius: BorderRadius.vertical(top: Radius.circular(26)),
                        ),
                        builder: (_) => PairMobileCentralSystemModal(
                          service: widget.service,
                        ),
                      );
                    },
                    style: ElevatedButton.styleFrom(
                      backgroundColor: MobileDesignSystem.primaryGreen,
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
                    ),
                    child: const Text('Scan QR', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700)),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            // Cloudflare Tunnel Mode Toggle
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(
                gradient: _useTunnel
                    ? const LinearGradient(
                        colors: [Color(0xFF0F3B2E), Color(0xFF07211A)],
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                      )
                    : LinearGradient(
                        colors: [const Color(0xFF142D24), const Color(0xFF0C1D17)],
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                      ),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(
                  color: _useTunnel
                      ? MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.5)
                      : Colors.white.withValues(alpha: 0.1),
                ),
              ),
              child: Row(
                children: [
                  Container(
                    width: 36,
                    height: 36,
                    decoration: BoxDecoration(
                      color: _useTunnel
                          ? MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)
                          : Colors.white.withValues(alpha: 0.05),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(
                      Icons.cloud_sync_rounded,
                      color: _useTunnel ? MobileDesignSystem.primaryGreenMint : Colors.white60,
                      size: 20,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Remote Connection',
                          style: TextStyle(
                            color: Colors.white,
                            fontSize: 13,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        Text(
                          'Works over mobile data and outside Wi-Fi',
                          style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.6),
                            fontSize: 11,
                          ),
                        ),
                      ],
                    ),
                  ),
                  Switch.adaptive(
                    value: _useTunnel,
                    activeThumbColor: MobileDesignSystem.primaryGreenMint,
                    activeTrackColor: MobileDesignSystem.primaryGreen.withValues(alpha: 0.5),
                    onChanged: (val) {
                      setState(() {
                        _useTunnel = val;
                      });
                      if (val && _tunnelCtrl.text.trim().isEmpty) {
                        _autoFetchTunnel(notify: true);
                      }
                    },
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            if (_useTunnel) ...[
              // Cloudflare Tunnel URL Input
              TextField(
                controller: _tunnelCtrl,
                style: const TextStyle(color: Colors.white, fontSize: 14),
                decoration: InputDecoration(
                  labelText: 'Cloudflare Tunnel WebSocket/HTTP URL',
                  labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7)),
                  hintText: 'https://<tunnel-id>.trycloudflare.com',
                  prefixIcon: const Icon(Icons.cloud_rounded, color: MobileDesignSystem.primaryGreenMint),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.05),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: BorderSide(color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: BorderSide(color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                  ),
                  focusedBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: const BorderSide(color: MobileDesignSystem.primaryGreenMint),
                  ),
                ),
              ),
              const SizedBox(height: 10),

              // Auto-Fetch Button from Central System
              SizedBox(
                width: double.infinity,
                child: OutlinedButton.icon(
                  onPressed: _isFetchingTunnel ? null : () => _autoFetchTunnel(notify: true),
                  icon: _isFetchingTunnel
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2, color: MobileDesignSystem.primaryGreenMint),
                        )
                      : const Icon(Icons.sync_rounded, size: 16),
                  label: Text(
                    _isFetchingTunnel ? 'Fetching tunnel from Laptop Central System...' : 'Auto-Fetch Active Tunnel from Laptop',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12),
                  ),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: MobileDesignSystem.primaryGreenMint,
                    side: BorderSide(color: MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.5)),
                    padding: const EdgeInsets.symmetric(vertical: 11),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                ),
              ),
              const SizedBox(height: 10),

              // Quick Action Chips: Paste & Active Preset
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  ActionChip(
                    avatar: const Icon(Icons.content_paste_rounded, size: 14, color: Colors.white70),
                    label: const Text('Paste from Clipboard', style: TextStyle(fontSize: 11, color: Colors.white)),
                    backgroundColor: Colors.white.withValues(alpha: 0.08),
                    side: BorderSide(color: Colors.white.withValues(alpha: 0.15)),
                    onPressed: () async {
                      final data = await Clipboard.getData(Clipboard.kTextPlain);
                      if (data?.text != null && data!.text!.trim().isNotEmpty) {
                        setState(() {
                          _tunnelCtrl.text = data.text!.trim();
                        });
                        if (context.mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              backgroundColor: Color(0xFF0C1D17),
                              content: Text('Pasted Cloudflare Tunnel URL from clipboard!', style: TextStyle(color: MobileDesignSystem.primaryGreenMint)),
                              duration: Duration(seconds: 1),
                            ),
                          );
                        }
                      }
                    },
                  ),
                  if (widget.service.cloudTunnelUrl.isNotEmpty)
                    ActionChip(
                      avatar: const Icon(Icons.bolt_rounded, size: 14, color: MobileDesignSystem.primaryGreenMint),
                      label: Text(
                        'Active: ${widget.service.cloudTunnelUrl.replaceAll("https://", "")}',
                        style: const TextStyle(fontSize: 10.5, color: Colors.white70),
                      ),
                      backgroundColor: MobileDesignSystem.primaryGreen.withValues(alpha: 0.12),
                      side: BorderSide(color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.3)),
                      onPressed: () {
                        setState(() {
                          _tunnelCtrl.text = widget.service.cloudTunnelUrl;
                        });
                      },
                    ),
                ],
              ),
            ] else ...[
              // Priority Architecture Card
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                decoration: BoxDecoration(
                  color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.hub_rounded, color: MobileDesignSystem.primaryGreenMint, size: 20),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Central Station: ${widget.service.csId}',
                            style: const TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w700),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            'Priority 1: Central System • Priority 2: Mobile Companion',
                            style: TextStyle(color: Colors.white.withValues(alpha: 0.65), fontSize: 10.5),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 14),

              // Auto-Discovery Button
              SizedBox(
                width: double.infinity,
                child: OutlinedButton.icon(
                  onPressed: widget.service.isAutoDiscoveringCS
                      ? null
                      : () async {
                          final found = await widget.service.autoDiscoverCentralSystem();
                          if (context.mounted) {
                            setState(() {
                              _hostCtrl.text = widget.service.host;
                              _portCtrl.text = widget.service.port.toString();
                            });
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(
                                backgroundColor: const Color(0xFF0C1D17),
                                content: Text(
                                  found
                                      ? 'Discovered Central System at ${widget.service.host}:${widget.service.port}!'
                                      : 'Could not auto-discover. Please check laptop Wi-Fi.',
                                  style: TextStyle(
                                    color: found ? MobileDesignSystem.primaryGreenMint : MobileDesignSystem.statusWarning,
                                  ),
                                ),
                              ),
                            );
                          }
                        },
                  icon: widget.service.isAutoDiscoveringCS
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2, color: MobileDesignSystem.primaryGreenMint),
                        )
                      : const Icon(Icons.radar_rounded, size: 16),
                  label: Text(
                    widget.service.isAutoDiscoveringCS ? 'Scanning Wi-Fi & UDP 8888...' : 'Auto-Discover Central System (UDP 8888)',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12),
                  ),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: MobileDesignSystem.primaryGreenMint,
                    side: BorderSide(color: MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.5)),
                    padding: const EdgeInsets.symmetric(vertical: 11),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                ),
              ),
              const SizedBox(height: 14),

              const SizedBox(height: 18),
              TextField(
                controller: _hostCtrl,
                style: const TextStyle(color: Colors.white, fontSize: 14.5),
                decoration: InputDecoration(
                  labelText: 'Central System IP / Hostname',
                  labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7)),
                  hintText: 'e.g. server LAN IP or *.trycloudflare.com',
                  prefixIcon: const Icon(Icons.dns_rounded,
                      color: MobileDesignSystem.primaryGreenMint),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.05),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: BorderSide(
                        color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: BorderSide(
                        color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                  ),
                  focusedBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide:
                        const BorderSide(color: MobileDesignSystem.primaryGreenMint),
                  ),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _portCtrl,
                keyboardType: TextInputType.number,
                style: const TextStyle(color: Colors.white, fontSize: 14.5),
                decoration: InputDecoration(
                  labelText: 'Central System Port',
                  labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7)),
                  hintText: '8080',
                  prefixIcon: const Icon(Icons.numbers_rounded,
                      color: MobileDesignSystem.primaryGreenMint),
                  filled: true,
                  fillColor: Colors.white.withValues(alpha: 0.05),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: BorderSide(
                        color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                  ),
                  enabledBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide: BorderSide(
                        color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
                  ),
                  focusedBorder: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                    borderSide:
                        const BorderSide(color: MobileDesignSystem.primaryGreenMint),
                  ),
                ),
              ),
            ],

            const SizedBox(height: 20),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                onPressed: () {
                  if (_useTunnel) {
                    final t = _tunnelCtrl.text.trim();
                    if (t.isNotEmpty) {
                      widget.service.setCloudTunnelUrl(t, enable: true);
                    } else {
                      widget.service.setCloudTunnelEnabled(true);
                    }
                  } else {
                    final h = _hostCtrl.text.trim();
                    final p = int.tryParse(_portCtrl.text.trim()) ?? 8080;
                    if (h.isNotEmpty) {
                      widget.service.setCloudTunnelEnabled(false);
                      widget.service.updateHost(h, p);
                    }
                  }
                  Navigator.pop(context);
                },
                icon: const Icon(Icons.sync_rounded),
                label: Text(
                  _useTunnel ? 'Connect via Cloudflare Tunnel' : 'Sync with Central System',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
                style: ElevatedButton.styleFrom(
                  backgroundColor: MobileDesignSystem.primaryGreen,
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 14),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                  elevation: 4,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

// ════════════════════════════════════════════════════════════════════════════
// PRIORITY HIERARCHY BADGE
// ════════════════════════════════════════════════════════════════════════════
class PriorityHierarchyBadge extends StatelessWidget {
  final String csId;
  const PriorityHierarchyBadge({super.key, this.csId = 'CS-1'});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.28)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
            decoration: BoxDecoration(
              color: MobileDesignSystem.primaryGreen,
              borderRadius: BorderRadius.circular(4),
            ),
            child: const Text(
              'P1',
              style: TextStyle(fontSize: 8.5, fontWeight: FontWeight.w900, color: Colors.white),
            ),
          ),
          const SizedBox(width: 4),
          Text(
            csId,
            style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: Colors.white),
          ),
          const SizedBox(width: 6),
          Icon(Icons.arrow_forward_rounded, size: 10, color: Colors.white.withValues(alpha: 0.4)),
          const SizedBox(width: 6),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(4),
            ),
            child: const Text(
              'P2',
              style: TextStyle(fontSize: 8.5, fontWeight: FontWeight.w900, color: Colors.white70),
            ),
          ),
          const SizedBox(width: 4),
          const Text(
            'Mobile',
            style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: Colors.white70),
          ),
        ],
      ),
    );
  }
}

// ════════════════════════════════════════════════════════════════════════════
// PAIR SMART PIN MODAL (WI-FI)
// ════════════════════════════════════════════════════════════════════════════
class PairPinModal extends StatefulWidget {
  final MobileServerService service;
  final VoidCallback? onPaired;

  const PairPinModal({super.key, required this.service, this.onPaired});

  @override
  State<PairPinModal> createState() => _PairPinModalState();
}

class _PairPinModalState extends State<PairPinModal> {
  final TextEditingController _pinIdCtrl = TextEditingController();
  final TextEditingController _aliasCtrl = TextEditingController();
  final TextEditingController _ssidCtrl = TextEditingController();
  final TextEditingController _passCtrl = TextEditingController();
  bool _isPairing = false;

  @override
  void initState() {
    super.initState();
    if (widget.service.checkpoints.isNotEmpty) {
      _ssidCtrl.text = widget.service.checkpoints.first.ssid;
      _passCtrl.text = widget.service.checkpoints.first.pass;
    }
    // Auto-scan Wi-Fi on modal open
    WidgetsBinding.instance.addPostFrameCallback((_) {
      widget.service.searchForSmartPins();
    });
  }

  @override
  void dispose() {
    _pinIdCtrl.dispose();
    _aliasCtrl.dispose();
    _ssidCtrl.dispose();
    _passCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      height: MediaQuery.of(context).size.height * 0.88,
      padding: EdgeInsets.only(
        bottom: MediaQuery.of(context).viewInsets.bottom + 20,
        top: 16,
        left: 20,
        right: 20,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Drag handle
          Center(
            child: Container(
              width: 44,
              height: 4,
              decoration: BoxDecoration(
                color: Colors.white24,
                borderRadius: BorderRadius.circular(4),
              ),
            ),
          ),
          const SizedBox(height: 16),

          // Header
          Row(
            children: [
              Container(
                width: 42,
                height: 42,
                decoration: BoxDecoration(
                  gradient: const LinearGradient(
                    colors: [MobileDesignSystem.primaryGreen, MobileDesignSystem.primaryGreenMint],
                  ),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: const Icon(Icons.add_link_rounded, color: Colors.white, size: 22),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Pair Smart Pin',
                      style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900, color: Colors.white),
                    ),
                    Text(
                      'Connect your Pin over Wi-Fi',
                      style: TextStyle(fontSize: 11, color: Colors.white.withValues(alpha: 0.6)),
                    ),
                  ],
                ),
              ),
              IconButton(
                onPressed: () => Navigator.pop(context),
                icon: const Icon(Icons.close_rounded, color: Colors.white54),
              ),
            ],
          ),
          const SizedBox(height: 14),

          // Connection Info Banner
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.04),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25)),
            ),
            child: Row(
              children: [
                const Icon(Icons.wifi_tethering_rounded, color: MobileDesignSystem.primaryGreenMint, size: 18),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Wi-Fi & Direct Setup',
                        style: TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w700),
                      ),
                      Text(
                        'Select a Pin on your Wi-Fi or connect directly in SecureLink-Setup mode (192.168.4.1).',
                        style: TextStyle(color: Colors.white.withValues(alpha: 0.65), fontSize: 10, height: 1.3),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),

          // Direct Wi-Fi Pairing View
          Expanded(
            child: _buildWifiPairingTab(),
          ),
        ],
      ),
    );
  }

  Widget _buildWifiPairingTab() {
    final discovered = widget.service.allDevices;

    return ListView(
      children: [
        // Real Discovered Smart Pins Section
        if (discovered.isNotEmpty) ...[
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'DETECTED ON NETWORK (${discovered.length})',
                style: const TextStyle(
                  color: MobileDesignSystem.primaryGreenMint,
                  fontSize: 11,
                  fontWeight: FontWeight.w900,
                  letterSpacing: 0.8,
                ),
              ),
              GestureDetector(
                onTap: () async {
                  await widget.service.searchForSmartPins();
                  setState(() {});
                },
                child: const Row(
                  children: [
                    Icon(Icons.refresh_rounded, size: 13, color: Colors.white70),
                    SizedBox(width: 3),
                    Text('Refresh', style: TextStyle(color: Colors.white70, fontSize: 11, fontWeight: FontWeight.w600)),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          ...discovered.map((dev) {
            final isPaired = widget.service.isPinPaired(dev.id);
            return Container(
              margin: const EdgeInsets.only(bottom: 8),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: isPaired
                    ? Colors.white.withValues(alpha: 0.03)
                    : MobileDesignSystem.primaryGreen.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(
                  color: isPaired
                      ? Colors.white12
                      : MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.35),
                ),
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.sensors_rounded,
                    color: dev.stateColor,
                    size: 22,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Text(
                              dev.id,
                              style: const TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.w800,
                                fontSize: 13.5,
                              ),
                            ),
                            const SizedBox(width: 6),
                            if (isPaired)
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
                                decoration: BoxDecoration(
                                  color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.25),
                                  borderRadius: BorderRadius.circular(4),
                                ),
                                child: const Text(
                                  'PAIRED',
                                  style: TextStyle(color: MobileDesignSystem.primaryGreenMint, fontSize: 8.5, fontWeight: FontWeight.w900),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 2),
                        Text(
                          '${dev.state} • ${dev.batteryWithRuntime} • ${dev.network}',
                          style: TextStyle(
                            color: Colors.white.withValues(alpha: 0.6),
                            fontSize: 10.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                  ElevatedButton(
                    onPressed: () async {
                      _pinIdCtrl.text = dev.id;
                      if (!isPaired) {
                        await widget.service.pairPin(dev.id, alias: _aliasCtrl.text.trim());
                        if (!mounted) return;
                        Navigator.pop(context);
                        widget.onPaired?.call();
                        ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(
                            backgroundColor: const Color(0xFF0C1D17),
                            content: Text(
                              'Pin ${dev.id} successfully paired!',
                              style: const TextStyle(color: MobileDesignSystem.primaryGreenMint),
                            ),
                          ),
                        );
                      }
                    },
                    style: ElevatedButton.styleFrom(
                      backgroundColor: isPaired
                          ? Colors.white12
                          : MobileDesignSystem.primaryGreen,
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      minimumSize: Size.zero,
                      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
                    ),
                    child: Text(
                      isPaired ? 'Selected' : '1-Tap Pair',
                      style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w800),
                    ),
                  ),
                ],
              ),
            );
          }),
          const SizedBox(height: 14),
          const Divider(color: Colors.white12),
          const SizedBox(height: 10),
        ],

        // Manual / Direct Setup Section
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.03),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: Colors.white10),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Manual Pin Pairing & Wi-Fi Provisioning:', style: TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w700)),
              const SizedBox(height: 6),
              Text(
                'Enter Pin ID to assign it directly, or boot Pin into Setup AP mode ("SecureLink-Setup") and push network credentials.',
                style: TextStyle(color: Colors.white.withValues(alpha: 0.65), fontSize: 10.5, height: 1.4),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),

        TextField(
          controller: _pinIdCtrl,
          style: const TextStyle(color: Colors.white, fontSize: 13.5),
          decoration: InputDecoration(
            labelText: 'Smart Pin ID',
            labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7), fontSize: 12),
            hintText: 'e.g. PIN-001 or PIN-005',
            prefixIcon: const Icon(Icons.tag_rounded, color: MobileDesignSystem.primaryGreenMint, size: 18),
            filled: true,
            fillColor: Colors.white.withValues(alpha: 0.04),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
          ),
        ),
        const SizedBox(height: 10),

        TextField(
          controller: _aliasCtrl,
          style: const TextStyle(color: Colors.white, fontSize: 13.5),
          decoration: InputDecoration(
            labelText: 'Student / Teacher Assignment (Alias)',
            labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7), fontSize: 12),
            hintText: 'e.g. Student: Juan Dela Cruz (Grade 10)',
            prefixIcon: const Icon(Icons.person_rounded, color: MobileDesignSystem.primaryGreenMint, size: 18),
            filled: true,
            fillColor: Colors.white.withValues(alpha: 0.04),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
          ),
        ),
        const SizedBox(height: 10),

        TextField(
          controller: _ssidCtrl,
          style: const TextStyle(color: Colors.white, fontSize: 13.5),
          decoration: InputDecoration(
            labelText: 'Wi-Fi Network SSID',
            labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7), fontSize: 12),
            prefixIcon: const Icon(Icons.wifi_rounded, color: MobileDesignSystem.primaryGreenMint, size: 18),
            filled: true,
            fillColor: Colors.white.withValues(alpha: 0.04),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
          ),
        ),
        const SizedBox(height: 10),

        TextField(
          controller: _passCtrl,
          obscureText: true,
          style: const TextStyle(color: Colors.white, fontSize: 13.5),
          decoration: InputDecoration(
            labelText: 'Wi-Fi Password',
            labelStyle: TextStyle(color: Colors.white.withValues(alpha: 0.7), fontSize: 12),
            prefixIcon: const Icon(Icons.lock_rounded, color: MobileDesignSystem.primaryGreenMint, size: 18),
            filled: true,
            fillColor: Colors.white.withValues(alpha: 0.04),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
          ),
        ),
        const SizedBox(height: 18),

        SizedBox(
          width: double.infinity,
          child: ElevatedButton.icon(
            onPressed: _isPairing
                ? null
                : () async {
                    final messenger = ScaffoldMessenger.of(context);
                    final navigator = Navigator.of(context);
                    setState(() => _isPairing = true);
                    final pinId = _pinIdCtrl.text.trim();
                    if (pinId.isEmpty) {
                      setState(() => _isPairing = false);
                      return;
                    }
                    final result = await widget.service.provisionPinWifiSetup(
                      pinId: pinId,
                      ssid: _ssidCtrl.text.trim(),
                      password: _passCtrl.text.trim(),
                      alias: _aliasCtrl.text.trim(),
                    );
                    if (!mounted) return;
                    setState(() => _isPairing = false);
                    if (result['success'] != true) {
                      messenger.showSnackBar(
                        SnackBar(
                          backgroundColor: const Color(0xFF991B1B),
                          content: Text(
                            result['error']?.toString() ??
                                'Failed to provision Pin Wi-Fi.',
                          ),
                        ),
                      );
                      return;
                    }
                    navigator.pop();
                    widget.onPaired?.call();
                    messenger.showSnackBar(
                      SnackBar(
                        backgroundColor: const Color(0xFF0C1D17),
                        content: Text(
                          'Smart Pin ${pinId.toUpperCase()} paired to ${widget.service.userName}!',
                          style: const TextStyle(color: MobileDesignSystem.primaryGreenMint),
                        ),
                      ),
                    );
                  },
            icon: _isPairing
                ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(color: Colors.white, strokeWidth: 2))
                : const Icon(Icons.check_circle_rounded),
            label: Text(
              _isPairing ? 'Provisioning Pin & Syncing CS...' : 'Pair & Connect Pin',
              style: const TextStyle(fontWeight: FontWeight.w800),
            ),
            style: ElevatedButton.styleFrom(
              backgroundColor: MobileDesignSystem.primaryGreen,
              foregroundColor: Colors.white,
              padding: const EdgeInsets.symmetric(vertical: 14),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
            ),
          ),
        ),
      ],
    );
  }
}

/// Bottom Sheet 2 — Pin & Network Setup (Server/Tunnel URL + Bluetooth Direct Wi-Fi Provisioning)
class PinNetworkSetupSheet extends StatefulWidget {
  final MobileServerService service;
  final VoidCallback? onOpenPairingModal;
  final bool embeddedInTab;

  const PinNetworkSetupSheet({
    super.key,
    required this.service,
    this.onOpenPairingModal,
    this.embeddedInTab = false,
  });

  static ({String host, int port}) parseServerEndpoint(
    String rawHost, {
    required String fallbackHost,
    required int fallbackPort,
  }) {
    final trimmed = rawHost.trim();
    if (trimmed.isEmpty) {
      return (host: fallbackHost, port: fallbackPort);
    }

    final lower = trimmed.toLowerCase();
    final bool hasScheme = trimmed.contains('://');
    final bool looksTls =
        lower.startsWith('https://') ||
        lower.startsWith('wss://') ||
        lower.contains('trycloudflare.com');

    if (hasScheme) {
      final parsed = Uri.tryParse(trimmed);
      if (parsed != null && parsed.host.isNotEmpty) {
        final int port = parsed.hasPort ? parsed.port : (looksTls ? 443 : 8080);
        return (host: trimmed, port: port);
      }
      return (host: fallbackHost, port: fallbackPort);
    }

    final parsedBare = Uri.tryParse('http://$trimmed');
    if (parsedBare != null && parsedBare.host.isNotEmpty) {
      final int port =
          parsedBare.hasPort ? parsedBare.port : (looksTls ? 443 : 8080);
      return (host: parsedBare.host, port: port);
    }
    return (host: fallbackHost, port: fallbackPort);
  }

  @override
  State<PinNetworkSetupSheet> createState() => _PinNetworkSetupSheetState();
}

class _PinNetworkSetupSheetState extends State<PinNetworkSetupSheet> {
  final BleProvisioningService _bleService = BleProvisioningService();
  late final TextEditingController _serverUrlCtrl;
  late final TextEditingController _ssidCtrl;
  late final TextEditingController _passCtrl;
  late final TextEditingController _pinHostCtrl;
  bool _obscurePass = true;
  bool _isSavingServer = false;
  bool _isDeployingWifi = false;
  bool _isResettingWifi = false;
  bool _isConnectingBle = false;
  bool _isTogglingBleMute = false;
  bool _pinHostManuallyEdited = false;
  DiscoveredBlePin? _selectedBlePin;
  String _lastSyncedProfileId = '';
  String _lastSyncedBaseUrl = '';

  String _activeServerHostValue() {
    if (widget.service.baseHttpUrl.trim().isNotEmpty) {
      return widget.service.baseHttpUrl.trim();
    }
    return '${widget.service.host}:${widget.service.port}';
  }

  @override
  void initState() {
    super.initState();
    _lastSyncedProfileId = widget.service.activeProfileId;
    _lastSyncedBaseUrl = _activeServerHostValue();
    widget.service.addListener(_onServiceChanged);
    _bleService.addListener(_onBleChanged);
    _serverUrlCtrl = TextEditingController(text: widget.service.baseHttpUrl);
    _ssidCtrl = TextEditingController();
    _passCtrl = TextEditingController();
    _pinHostCtrl = TextEditingController(text: _lastSyncedBaseUrl);
    _pinHostCtrl.addListener(() {
      if (_pinHostCtrl.text.trim() != _activeServerHostValue()) {
        _pinHostManuallyEdited = true;
      }
    });
    if (_bleService.discoveredPins.isNotEmpty) {
      _selectedBlePin = _bleService.discoveredPins.first;
    }
  }

  @override
  void didUpdateWidget(covariant PinNetworkSetupSheet oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.service != widget.service) {
      oldWidget.service.removeListener(_onServiceChanged);
      widget.service.addListener(_onServiceChanged);
    }
  }

  void _onBleChanged() {
    if (!mounted) return;
    final pins = _bleService.discoveredPins;
    if (pins.isEmpty && !_bleService.isBusy) {
      _selectedBlePin = null;
    } else if (_selectedBlePin == null && pins.isNotEmpty) {
      _selectedBlePin = pins.first;
    } else if (_selectedBlePin != null && pins.isNotEmpty) {
      final refreshed = pins.where((p) => p.id == _selectedBlePin!.id);
      _selectedBlePin = refreshed.isNotEmpty ? refreshed.first : pins.first;
    }
    setState(() {});
  }

  void _onServiceChanged() {
    if (!mounted) return;
    final activeHost = _activeServerHostValue();
    if (_lastSyncedProfileId != widget.service.activeProfileId ||
        _lastSyncedBaseUrl != activeHost) {
      _lastSyncedProfileId = widget.service.activeProfileId;
      _lastSyncedBaseUrl = activeHost;
      _serverUrlCtrl.text = widget.service.baseHttpUrl;
      if (!_pinHostManuallyEdited || _pinHostCtrl.text.trim().isEmpty) {
        _pinHostCtrl.text = activeHost;
      }
    }
    setState(() {});
  }

  @override
  void dispose() {
    widget.service.removeListener(_onServiceChanged);
    _bleService.removeListener(_onBleChanged);
    _serverUrlCtrl.dispose();
    _ssidCtrl.dispose();
    _passCtrl.dispose();
    _pinHostCtrl.dispose();
    super.dispose();
  }

  String _targetPinId() {
    if (_selectedBlePin != null) {
      return _selectedBlePin!.shortPinId;
    }
    return widget.service.primaryConnectedPin?.id ??
        (widget.service.devices.isNotEmpty
            ? widget.service.devices.first.id
            : 'PIN-F360');
  }

  Future<void> _pasteServerUrl() async {
    final clip = await Clipboard.getData('text/plain');
    final text = clip?.text?.trim() ?? '';
    if (text.isNotEmpty && mounted) {
      setState(() {
        _serverUrlCtrl.text = text;
        _pinHostCtrl.text = text;
        _pinHostManuallyEdited = false;
      });
    }
  }

  Future<void> _connectAndSaveServer() async {
    final raw = _serverUrlCtrl.text.trim();
    if (raw.isEmpty) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _isSavingServer = true);
    await widget.service.connectAndSaveServerUrl(raw);
    if (!mounted) return;
    setState(() {
      _isSavingServer = false;
      _pinHostManuallyEdited = false;
      _pinHostCtrl.text = _activeServerHostValue();
      _lastSyncedBaseUrl = _pinHostCtrl.text;
    });
    messenger.showSnackBar(
      SnackBar(
        backgroundColor: MobileDesignSystem.surface1,
        content: Text(
          'Saved server endpoint: ${widget.service.baseHttpUrl}',
          style: const TextStyle(color: MobileDesignSystem.primaryGreenMint),
        ),
      ),
    );
  }

  Future<void> _scanForNearbyPins() async {
    final pins = await _bleService.scanForNearbyPins();
    if (!mounted) return;
    setState(() {
      _selectedBlePin = pins.isNotEmpty ? pins.first : _bleService.connectedPin;
    });
  }

  Future<void> _connectSelectedBlePin(DiscoveredBlePin pin) async {
    if (_isConnectingBle || _isDeployingWifi || _isResettingWifi) return;
    final messenger = ScaffoldMessenger.of(context);
    setState(() {
      _isConnectingBle = true;
      _selectedBlePin = pin;
    });
    final ok = await _bleService.connectToPin(pin);
    if (ok) {
      await widget.service.pairPinViaBluetooth(
        pinId: _bleService.connectedPinId ?? pin.shortPinId,
      );
    }
    if (!mounted) return;
    setState(() => _isConnectingBle = false);
    messenger.showSnackBar(
      SnackBar(
        backgroundColor: ok
            ? MobileDesignSystem.surface1
            : MobileDesignSystem.statusDanger,
        content: Text(
          ok
              ? 'Connected to ${pin.name} over Bluetooth (Offline Control Active).'
              : _bleService.status.message,
          style: TextStyle(
            color: ok ? MobileDesignSystem.primaryGreenMint : Colors.white,
          ),
        ),
      ),
    );
  }

  Future<void> _disconnectBlePin() async {
    await _bleService.disconnectPin(userInitiated: true);
    if (!mounted) return;
    setState(() {});
  }

  Future<void> _toggleBleMute() async {
    if (widget.service.isActiveProfileTrustedContact ||
        !_bleService.isPinConnected ||
        _isTogglingBleMute) {
      return;
    }
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _isTogglingBleMute = true);
    final ok = await _bleService.setPinMuted(!_bleService.isConnectedPinMuted);
    if (!mounted) return;
    setState(() => _isTogglingBleMute = false);
    if (!ok) {
      messenger.showSnackBar(
        SnackBar(
          backgroundColor: MobileDesignSystem.statusDanger,
          content: Text(
            _bleService.lastControlError ??
                'Failed to toggle Pin mic over Bluetooth.',
          ),
        ),
      );
    }
  }

  bool _isLocalPlaceholderHost(String raw) {
    final clean = raw.trim().toLowerCase();
    return clean.isEmpty ||
        clean.contains('127.0.0.1') ||
        clean.contains('localhost');
  }

  Future<void> _deployWifiToPin() async {
    final ssid = _ssidCtrl.text.trim();
    if (ssid.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          backgroundColor: MobileDesignSystem.statusDanger,
          content: Text('Please enter a Wi-Fi SSID first.'),
        ),
      );
      return;
    }

    final messenger = ScaffoldMessenger.of(context);
    final rawHost = _pinHostCtrl.text.trim();
    final effectiveHost =
        rawHost.isNotEmpty ? rawHost : _activeServerHostValue();

    // 1. Primary Phone-Only Flow: Direct Bluetooth provisioning to selected/connected pin
    final targetBlePin = _selectedBlePin ?? _bleService.connectedPin;
    if (targetBlePin != null) {
      final String bleHost =
          _isLocalPlaceholderHost(rawHost) ? '' : rawHost;
      final bool stayConnected =
          !widget.service.isConnected || _bleService.isPinConnected;
      setState(() => _isDeployingWifi = true);
      try {
        final bleResult = await _bleService.provisionPin(
          pin: targetBlePin,
          ssid: ssid,
          password: _passCtrl.text,
          host: bleHost,
          keepConnected: stayConnected,
        );
        if (!mounted) return;
        final ok = bleResult.stage == BleProvisionStage.connected;
        if (ok) {
          if (!_bleService.isPinConnected) {
            _selectedBlePin = null;
            _bleService.clearDiscoveredPins();
          }
          if (bleHost.isNotEmpty && bleHost != widget.service.baseHttpUrl) {
            await widget.service.connectAndSaveServerUrl(bleHost);
          }
        }
        if (!mounted) return;
        final String successMsg = !widget.service.isConnected
            ? 'Wi-Fi "$ssid" connected on ${targetBlePin.name} (${bleResult.connectedIp ?? "online"}). Pin remains in offline mode until desktop server comes online.'
            : 'Wi-Fi "$ssid" connected on ${targetBlePin.name} (${bleResult.connectedIp ?? "online"})!';
        messenger.showSnackBar(
          SnackBar(
            backgroundColor: ok
                ? MobileDesignSystem.surface1
                : MobileDesignSystem.statusDanger,
            content: Text(
              ok ? successMsg : bleResult.message,
              style: TextStyle(
                color: ok ? MobileDesignSystem.primaryGreenMint : Colors.white,
              ),
            ),
          ),
        );
        if (ok && !widget.embeddedInTab && mounted) Navigator.pop(context);
      } finally {
        if (mounted) setState(() => _isDeployingWifi = false);
      }
      return;
    }

    // 2. Fallback OTA only when no BLE pin is selected AND pin is already online on server
    final hasOnlinePin = widget.service.primaryConnectedPin?.online == true;
    if (!hasOnlinePin) {
      messenger.showSnackBar(
        const SnackBar(
          backgroundColor: MobileDesignSystem.warmAmber,
          content: Text(
            'Tap "Find nearby badge" and select your SecureLink badge first.',
            style: TextStyle(color: Color(0xFF071511), fontWeight: FontWeight.w700),
          ),
        ),
      );
      return;
    }

    setState(() => _isDeployingWifi = true);
    try {
      final endpoint = PinNetworkSetupSheet.parseServerEndpoint(
        effectiveHost,
        fallbackHost: widget.service.host,
        fallbackPort: widget.service.port,
      );
      final chk = WifiCheckpoint(
        id: 'chk_${DateTime.now().millisecondsSinceEpoch}',
        name: ssid,
        ssid: ssid,
        pass: _passCtrl.text,
        serverIp: endpoint.host,
        serverPort: endpoint.port,
      );
      final ok = await widget.service.deployCheckpoint(
        chk,
        target: _targetPinId(),
      );
      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(
          backgroundColor: ok
              ? MobileDesignSystem.surface1
              : MobileDesignSystem.statusDanger,
          content: Text(
            ok
                ? 'Wi-Fi "$ssid" queued via Central System OTA.'
                : 'Central System OTA failed. Scan for the pin via Bluetooth to provision directly.',
            style: TextStyle(
              color: ok ? MobileDesignSystem.primaryGreenMint : Colors.white,
            ),
          ),
        ),
      );
      if (ok && !widget.embeddedInTab && mounted) Navigator.pop(context);
    } finally {
      if (mounted) setState(() => _isDeployingWifi = false);
    }
  }

  Future<void> _confirmResetPinWifi() async {
    final targetBlePin = _selectedBlePin ?? _bleService.connectedPin;
    final bool hasBleTarget = targetBlePin != null;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dlgCtx) => AlertDialog(
        backgroundColor: MobileDesignSystem.surfaceSheet,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: const BorderSide(color: MobileDesignSystem.surfaceBorder),
        ),
        title: const Text(
          'Reset Pin Wi-Fi?',
          style: TextStyle(color: Colors.white, fontWeight: FontWeight.w800),
        ),
        content: Text(
          hasBleTarget
              ? 'This clears saved Wi-Fi networks on ${targetBlePin.name} over Bluetooth so you can provision a new 2.4 GHz network immediately.'
              : 'This sends a Wi-Fi reset command via Central System OTA so the badge restarts Bluetooth Wi-Fi provisioning.',
          style: const TextStyle(color: Colors.white70, fontSize: 13),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dlgCtx, false),
            child: const Text('Cancel', style: TextStyle(color: Colors.white60)),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dlgCtx, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: MobileDesignSystem.statusDanger,
              foregroundColor: Colors.white,
            ),
            child: const Text('Reset Wi-Fi'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    final messenger = ScaffoldMessenger.of(context);
    if (targetBlePin != null) {
      setState(() => _isResettingWifi = true);
      try {
        final res = await _bleService.resetPinWifi(
          pin: targetBlePin,
          keepConnected: _bleService.isPinConnected,
        );
        if (!mounted) return;
        messenger.showSnackBar(
          SnackBar(
            backgroundColor: res.isError
                ? MobileDesignSystem.statusDanger
                : MobileDesignSystem.surface1,
            content: Text(
              res.message,
              style: TextStyle(
                color: res.isError
                    ? Colors.white
                    : MobileDesignSystem.primaryGreenMint,
              ),
            ),
          ),
        );
      } finally {
        if (mounted) setState(() => _isResettingWifi = false);
      }
      return;
    }

    setState(() => _isResettingWifi = true);
    try {
      await widget.service.forgetWifi(target: 'ALL');
    } finally {
      if (mounted) setState(() => _isResettingWifi = false);
    }
    if (!mounted) return;
    messenger.showSnackBar(
      const SnackBar(
        backgroundColor: MobileDesignSystem.surface1,
        content: Text(
          'Reset command queued via OTA. Tap "Find nearby badge" to set up Wi-Fi again.',
          style: TextStyle(color: MobileDesignSystem.primaryGreenMint),
        ),
      ),
    );
    if (!widget.embeddedInTab && mounted) Navigator.pop(context);
  }

  InputDecoration _fieldDecoration({
    required String label,
    required String hint,
    Widget? suffixIcon,
  }) {
    return InputDecoration(
      labelText: label,
      labelStyle: const TextStyle(color: Colors.white60, fontSize: 12),
      hintText: hint,
      hintStyle: TextStyle(color: Colors.white.withValues(alpha: 0.3), fontSize: 12),
      suffixIcon: suffixIcon,
      filled: true,
      fillColor: MobileDesignSystem.bgDark,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: MobileDesignSystem.surfaceBorder),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: MobileDesignSystem.surfaceBorder),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: MobileDesignSystem.primaryGreen),
      ),
    );
  }

  void _openQrPairing() {
    if (!widget.embeddedInTab) {
      Navigator.pop(context);
    }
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

  Widget _buildManualUrlControls() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TextField(
          controller: _serverUrlCtrl,
          style: MobileDesignSystem.mono(fontSize: 12.5, color: Colors.white),
          decoration: _fieldDecoration(
            label: 'Central System / Tunnel URL',
            hint: 'https://<tunnel>.trycloudflare.com or http://LAN-IP:8080',
          ),
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: SizedBox(
                height: 44,
                child: OutlinedButton.icon(
                  onPressed: _pasteServerUrl,
                  icon: const Icon(Icons.content_paste_rounded, size: 16),
                  label: const Text(
                    'Paste URL',
                    style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
                  ),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: Colors.white,
                    backgroundColor: MobileDesignSystem.surface1,
                    side: const BorderSide(color: MobileDesignSystem.surfaceBorder),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: SizedBox(
                height: 44,
                child: OutlinedButton.icon(
                  onPressed: _isSavingServer ? null : _connectAndSaveServer,
                  icon: _isSavingServer
                      ? const SizedBox(
                          width: 15,
                          height: 15,
                          child: CircularProgressIndicator(
                            color: MobileDesignSystem.primaryGreenMint,
                            strokeWidth: 2,
                          ),
                        )
                      : const Icon(Icons.bolt_rounded, size: 17),
                  label: const Text(
                    'Connect & Save',
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13),
                  ),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: MobileDesignSystem.primaryGreenMint,
                    backgroundColor: MobileDesignSystem.primaryGreen.withValues(alpha: 0.14),
                    side: BorderSide(
                      color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.50),
                    ),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildSectionAContent() {
    final bool plain = widget.service.isPlainLanguageMode;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          plain
              ? '1. Connect to the dashboard'
              : 'SECTION A • SERVER / CLOUDFLARE TUNNEL',
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: MobileDesignSystem.mono(
            fontSize: 10.5,
            color: MobileDesignSystem.primaryGreenMint,
            letterSpacing: 0.4,
          ),
        ),
        const SizedBox(height: 12),
        Container(
          width: double.infinity,
          decoration: BoxDecoration(
            color: MobileDesignSystem.primaryGreen,
            borderRadius: BorderRadius.circular(14),
            boxShadow: [
              BoxShadow(
                color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.28),
                blurRadius: 18,
                offset: const Offset(0, 6),
              ),
            ],
          ),
          child: Material(
            color: Colors.transparent,
            child: InkWell(
              onTap: _openQrPairing,
              borderRadius: BorderRadius.circular(14),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
                child: Row(
                  children: [
                    Container(
                      width: 36,
                      height: 36,
                      decoration: BoxDecoration(
                        color: const Color(0xFF071511).withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: const Icon(
                        Icons.qr_code_scanner_rounded,
                        size: 21,
                        color: Color(0xFF071511),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Text(
                            'Scan dashboard QR code',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: Color(0xFF071511),
                              fontSize: 14.5,
                              fontWeight: FontWeight.w900,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            'Use the QR code shown on the SecureLink dashboard.',
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: const Color(0xFF071511).withValues(alpha: 0.78),
                              fontSize: 11.5,
                              fontWeight: FontWeight.w600,
                              height: 1.25,
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 6),
                    const Icon(
                      Icons.chevron_right_rounded,
                      color: Color(0xFF071511),
                      size: 20,
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
        if (!plain) ...[
          const SizedBox(height: 14),
          Row(
            children: [
              const Expanded(child: Divider(color: Colors.white12, thickness: 1)),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 10),
                child: Text(
                  'OR CONNECT MANUALLY',
                  style: MobileDesignSystem.mono(
                    fontSize: 10,
                    color: Colors.white38,
                    letterSpacing: 0.6,
                  ),
                ),
              ),
              const Expanded(child: Divider(color: Colors.white12, thickness: 1)),
            ],
          ),
          const SizedBox(height: 12),
          _buildManualUrlControls(),
        ] else ...[
          const SizedBox(height: 12),
          Container(
            decoration: BoxDecoration(
              color: MobileDesignSystem.filterTrackBg,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
            ),
            child: Theme(
              data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
              child: ExpansionTile(
                initiallyExpanded: false,
                tilePadding: const EdgeInsets.symmetric(horizontal: 12),
                childrenPadding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
                iconColor: Colors.white60,
                collapsedIconColor: Colors.white54,
                title: const Text(
                  'Advanced: Enter dashboard address',
                  style: TextStyle(
                    color: Colors.white70,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                children: [_buildManualUrlControls()],
              ),
            ),
          ),
        ],
      ],
    );
  }

  Color _rssiColor(int rssi) {
    if (rssi >= -65) return MobileDesignSystem.primaryGreenMint;
    if (rssi >= -80) return MobileDesignSystem.warmAmber;
    return MobileDesignSystem.statusDanger;
  }

  Widget _buildBleStatusBanner(BleProvisionStatus bleStatus) {
    final bool isError = bleStatus.isError;
    final bool isConnected = bleStatus.stage == BleProvisionStage.connected;
    final Color accent = isError
        ? MobileDesignSystem.statusDanger
        : (isConnected
            ? MobileDesignSystem.primaryGreenMint
            : MobileDesignSystem.warmAmber);

    String headline;
    switch (bleStatus.stage) {
      case BleProvisionStage.connecting:
        headline = 'Connecting to Pin';
        break;
      case BleProvisionStage.sendingWifi:
        headline = 'Sending Wi-Fi';
        break;
      case BleProvisionStage.joiningWifi:
        headline = 'Pin Joining Wi-Fi';
        break;
      case BleProvisionStage.connected:
        headline = 'Connected!';
        break;
      case BleProvisionStage.failed:
        headline = bleStatus.isWifiTimeout
            ? 'Wi-Fi Connection Timed Out'
            : 'Provisioning Notice';
        break;
      case BleProvisionStage.scanning:
        headline = 'Scanning Nearby Bluetooth Pins';
        break;
      default:
        headline = 'Bluetooth Direct Pairing';
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.11),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: accent.withValues(alpha: 0.42)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            isError
                ? Icons.error_outline_rounded
                : (isConnected
                    ? Icons.check_circle_outline_rounded
                    : Icons.bluetooth_searching_rounded),
            color: accent,
            size: 18,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  headline,
                  style: TextStyle(
                    color: accent,
                    fontSize: 12,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  bleStatus.message,
                  style: TextStyle(
                    color: Colors.white.withValues(alpha: 0.85),
                    fontSize: 11.5,
                    height: 1.35,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildConnectedBleControlCard(bool isTrustedReadOnly) {
    final bleState = _bleService.connectedPinState;
    final bool isMuted = _bleService.isConnectedPinMuted;
    final String pinId = _bleService.connectedPinId ??
        _bleService.connectedPin?.shortPinId ??
        'PIN';
    final bool isOfflineMode =
        !widget.service.isConnected || (bleState?.offlineMode ?? true);
    final Color cardAccent = isMuted
        ? MobileDesignSystem.warmAmber
        : MobileDesignSystem.primaryGreenMint;

    final String wifiLine;
    if (bleState?.wifiConnected == true) {
      final ssidLabel =
          bleState!.wifiSsid.isNotEmpty ? bleState.wifiSsid : 'Connected';
      final ipLabel =
          bleState.ipAddress.isNotEmpty ? ' (${bleState.ipAddress})' : '';
      wifiLine = 'Wi-Fi: $ssidLabel$ipLabel';
    } else {
      wifiLine = 'No Wi-Fi — Running in Offline Mode';
    }
    final String savedClipSuffix = (bleState != null && bleState.offlineFiles > 0)
        ? ' • ${bleState.offlineFiles} offline clip(s)'
        : '';

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: cardAccent.withValues(alpha: 0.09),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: cardAccent.withValues(alpha: 0.48)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            spacing: 6,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                pinId,
                style: MobileDesignSystem.mono(
                  fontSize: 13,
                  fontWeight: FontWeight.w800,
                  color: Colors.white,
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                decoration: BoxDecoration(
                  color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.2),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(
                    color: MobileDesignSystem.primaryGreenMint.withValues(alpha: 0.5),
                  ),
                ),
                child: Text(
                  'BLE CONNECTED',
                  style: MobileDesignSystem.mono(
                    fontSize: 9.5,
                    fontWeight: FontWeight.w800,
                    color: MobileDesignSystem.primaryGreenMint,
                  ),
                ),
              ),
              if (isOfflineMode)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                  decoration: BoxDecoration(
                    color: MobileDesignSystem.warmAmber.withValues(alpha: 0.16),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(
                      color: MobileDesignSystem.warmAmber.withValues(alpha: 0.45),
                    ),
                  ),
                  child: Text(
                    'OFFLINE MODE ACTIVE',
                    style: MobileDesignSystem.mono(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w800,
                      color: const Color(0xFFFCD34D),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            '$wifiLine$savedClipSuffix',
            style: TextStyle(
              color: Colors.white.withValues(alpha: 0.78),
              fontSize: 11.5,
            ),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: SizedBox(
                  height: 40,
                  child: ElevatedButton.icon(
                    onPressed: (isTrustedReadOnly || _isTogglingBleMute)
                        ? null
                        : _toggleBleMute,
                    icon: _isTogglingBleMute
                        ? const SizedBox(
                            width: 14,
                            height: 14,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Icon(
                            isMuted ? Icons.mic_rounded : Icons.mic_off_rounded,
                            size: 16,
                          ),
                    label: Text(
                      isMuted ? 'Unmute Pin Mic' : 'Mute Pin Mic',
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontWeight: FontWeight.w800,
                        fontSize: 12.5,
                      ),
                    ),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: isMuted
                          ? MobileDesignSystem.warmAmber
                          : MobileDesignSystem.ctaDarkTop,
                      foregroundColor: isMuted
                          ? const Color(0xFF071511)
                          : Colors.white,
                      side: BorderSide(
                        color: isMuted
                            ? MobileDesignSystem.warmAmber
                            : MobileDesignSystem.primaryGreen.withValues(alpha: 0.55),
                      ),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(10),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 6),
              Tooltip(
                message: 'Refresh Pin Status',
                child: SizedBox(
                  height: 40,
                  width: 40,
                  child: OutlinedButton(
                    onPressed: () => _bleService.requestPinStatus(),
                    style: OutlinedButton.styleFrom(
                      padding: EdgeInsets.zero,
                      foregroundColor: Colors.white70,
                      side: const BorderSide(color: MobileDesignSystem.surfaceBorder),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(10),
                      ),
                    ),
                    child: const Icon(Icons.refresh_rounded, size: 17),
                  ),
                ),
              ),
              const SizedBox(width: 6),
              SizedBox(
                height: 40,
                child: OutlinedButton(
                  onPressed: _disconnectBlePin,
                  style: OutlinedButton.styleFrom(
                    foregroundColor: Colors.white70,
                    side: const BorderSide(color: MobileDesignSystem.surfaceBorder),
                    padding: const EdgeInsets.symmetric(horizontal: 10),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(10),
                    ),
                  ),
                  child: const Text(
                    'Disconnect',
                    style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildSectionBContent() {
    final bool isTrustedReadOnly = widget.service.isActiveProfileTrustedContact;
    final bool plain = widget.service.isPlainLanguageMode;
    final bleStatus = _bleService.status;
    final discoveredPins = _bleService.discoveredPins;
    final bool isScanning = _bleService.isScanning;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          plain
              ? '2. Connect your badge'
              : 'SECTION B • PIN WI-FI PROVISIONING (BLUETOOTH)',
          style: MobileDesignSystem.mono(
            fontSize: 10.5,
            color: MobileDesignSystem.warmAmber,
            letterSpacing: 0.5,
          ),
        ),
        if (isTrustedReadOnly) ...[
          const SizedBox(height: 10),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: MobileDesignSystem.warmAmber.withValues(alpha: 0.12),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(
                color: MobileDesignSystem.warmAmber.withValues(alpha: 0.42),
              ),
            ),
            child: const Row(
              children: [
                Icon(
                  Icons.lock_outline_rounded,
                  color: MobileDesignSystem.warmAmber,
                  size: 18,
                ),
                SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'View-Only • Trusted Contact: Hardware mute and Pin Wi-Fi provisioning are restricted to Guardian or Self roles.',
                    style: TextStyle(
                      color: Color(0xFFFDE68A),
                      fontSize: 11.5,
                      height: 1.35,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: 10),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: MobileDesignSystem.surface1,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: MobileDesignSystem.surfaceBorder),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(
                Icons.bluetooth_rounded,
                color: MobileDesignSystem.primaryGreenMint,
                size: 18,
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  'Find your nearby badge with Bluetooth. You can control its microphone and set up Wi-Fi even if the dashboard is offline.',
                  style: TextStyle(
                    color: Colors.white.withValues(alpha: 0.78),
                    fontSize: 11.5,
                    height: 1.35,
                  ),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          height: 44,
          child: OutlinedButton.icon(
            onPressed: (isTrustedReadOnly ||
                    isScanning ||
                    _isDeployingWifi ||
                    _isResettingWifi ||
                    _isConnectingBle ||
                    _bleService.isBusy)
                ? null
                : _scanForNearbyPins,
            icon: isScanning
                ? const SizedBox(
                    width: 15,
                    height: 15,
                    child: CircularProgressIndicator(
                      color: MobileDesignSystem.primaryGreenMint,
                      strokeWidth: 2,
                    ),
                  )
                : const Icon(Icons.bluetooth_searching_rounded, size: 18),
            label: Text(
              isScanning
                  ? 'Scanning for SecureLink Pins...'
                  : 'Find nearby badge',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13),
            ),
            style: OutlinedButton.styleFrom(
              foregroundColor: MobileDesignSystem.primaryGreenMint,
              backgroundColor: MobileDesignSystem.primaryGreen.withValues(alpha: 0.12),
              side: BorderSide(
                color: MobileDesignSystem.primaryGreen.withValues(alpha: 0.50),
              ),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            ),
          ),
        ),
        if (_bleService.isPinConnected) ...[
          const SizedBox(height: 10),
          _buildConnectedBleControlCard(isTrustedReadOnly),
        ],
        if (discoveredPins.isNotEmpty) ...[
          const SizedBox(height: 10),
          ...discoveredPins.map((pin) {
            final bool selected = _selectedBlePin?.id == pin.id;
            final bool connectedToThis =
                _bleService.isPinConnected && _bleService.connectedPin?.id == pin.id;
            final rssiColor = _rssiColor(pin.rssi);
            return Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: InkWell(
                onTap: (isTrustedReadOnly || _isDeployingWifi || _isResettingWifi)
                    ? null
                    : () => setState(
                          () => _selectedBlePin = selected ? null : pin,
                        ),
                borderRadius: BorderRadius.circular(12),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                  decoration: BoxDecoration(
                    color: (selected || connectedToThis)
                        ? MobileDesignSystem.primaryGreen.withValues(alpha: 0.14)
                        : MobileDesignSystem.bgDark,
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: (selected || connectedToThis)
                          ? MobileDesignSystem.primaryGreenMint
                          : MobileDesignSystem.surfaceBorder,
                    ),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        selected
                            ? Icons.radio_button_checked_rounded
                            : Icons.radio_button_off_rounded,
                        color: (selected || connectedToThis)
                            ? MobileDesignSystem.primaryGreenMint
                            : Colors.white54,
                        size: 18,
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              pin.name,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.w700,
                                fontSize: 13,
                              ),
                            ),
                            Text(
                              '${pin.id} • ${pin.rssi} dBm',
                              style: MobileDesignSystem.mono(
                                fontSize: 10,
                                color: rssiColor,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 8),
                      SizedBox(
                        height: 30,
                        child: OutlinedButton(
                          onPressed: (isTrustedReadOnly ||
                                  _isDeployingWifi ||
                                  _isResettingWifi ||
                                  _isConnectingBle)
                              ? null
                              : (connectedToThis
                                  ? _disconnectBlePin
                                  : () => _connectSelectedBlePin(pin)),
                          style: OutlinedButton.styleFrom(
                            padding: const EdgeInsets.symmetric(horizontal: 10),
                            foregroundColor: connectedToThis
                                ? MobileDesignSystem.primaryGreenMint
                                : Colors.white,
                            side: BorderSide(
                              color: connectedToThis
                                  ? MobileDesignSystem.primaryGreenMint
                                  : MobileDesignSystem.surfaceBorder,
                            ),
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(8),
                            ),
                          ),
                          child: Text(
                            connectedToThis ? 'Connected' : 'Connect',
                            style: const TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          }),
        ],
        if (bleStatus.stage != BleProvisionStage.idle || bleStatus.isError) ...[
          const SizedBox(height: 10),
          _buildBleStatusBanner(bleStatus),
        ],
        const SizedBox(height: 12),
        TextField(
          controller: _ssidCtrl,
          enabled: !isTrustedReadOnly,
          style: const TextStyle(color: Colors.white, fontSize: 13.5),
          decoration: _fieldDecoration(
            label: 'Wi-Fi network name',
            hint: '2.4 GHz Wi-Fi or Phone Hotspot',
          ),
        ),
        const SizedBox(height: 10),
        TextField(
          controller: _passCtrl,
          enabled: !isTrustedReadOnly,
          obscureText: _obscurePass,
          style: const TextStyle(color: Colors.white, fontSize: 13.5),
          decoration: _fieldDecoration(
            label: 'Wi-Fi Password',
            hint: 'Network password',
            suffixIcon: IconButton(
              onPressed: isTrustedReadOnly
                  ? null
                  : () => setState(() => _obscurePass = !_obscurePass),
              icon: Icon(
                _obscurePass ? Icons.visibility_off_rounded : Icons.visibility_rounded,
                color: Colors.white54,
                size: 18,
              ),
            ),
          ),
        ),
        const SizedBox(height: 10),
        TextField(
          controller: _pinHostCtrl,
          enabled: !isTrustedReadOnly,
          style: MobileDesignSystem.mono(fontSize: 12.5, color: Colors.white),
          decoration: _fieldDecoration(
            label: 'Dashboard address',
            hint: 'https://<tunnel>.trycloudflare.com or server LAN IP',
          ),
        ),
        const SizedBox(height: 14),
        SizedBox(
          width: double.infinity,
          height: 48,
          child: ElevatedButton.icon(
            onPressed: (isTrustedReadOnly ||
                    _isDeployingWifi ||
                    _isResettingWifi ||
                    _bleService.isBusy)
                ? null
                : _deployWifiToPin,
            icon: _isDeployingWifi
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(
                      color: Color(0xFF071511),
                      strokeWidth: 2,
                    ),
                  )
                : const Icon(Icons.wifi_protected_setup_rounded, size: 18),
            label: Text(
              _isDeployingWifi ? 'Sending Wi-Fi settings…' : 'Send Wi-Fi settings',
              style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14),
            ),
            style: ElevatedButton.styleFrom(
              backgroundColor: MobileDesignSystem.primaryGreen,
              foregroundColor: const Color(0xFF071511),
              disabledBackgroundColor: Colors.white.withValues(alpha: 0.08),
              disabledForegroundColor: Colors.white38,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
            ),
          ),
        ),
        const SizedBox(height: 10),
        ExpansionTile(
          tilePadding: EdgeInsets.zero,
          title: const Text('Advanced & recovery'),
          children: [
        SizedBox(
          width: double.infinity,
          height: 44,
          child: OutlinedButton.icon(
            onPressed: (isTrustedReadOnly ||
                    _isDeployingWifi ||
                    _isResettingWifi ||
                    _bleService.isBusy)
                ? null
                : _confirmResetPinWifi,
            icon: _isResettingWifi
                ? const SizedBox(
                    width: 15,
                    height: 15,
                    child: CircularProgressIndicator(
                      color: MobileDesignSystem.statusDanger,
                      strokeWidth: 2,
                    ),
                  )
                : const Icon(Icons.restart_alt_rounded, size: 17),
            label: Text(
              _isResettingWifi ? 'Resetting badge Wi-Fi…' : 'Reset badge Wi-Fi',
              style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5),
            ),
            style: OutlinedButton.styleFrom(
              foregroundColor: MobileDesignSystem.statusDanger,
              disabledForegroundColor: Colors.white38,
              side: BorderSide(
                color: isTrustedReadOnly
                    ? Colors.white12
                    : MobileDesignSystem.statusDanger.withValues(alpha: 0.65),
              ),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            ),
          ),
        ),
          ],
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    if (widget.embeddedInTab) {
      return SingleChildScrollView(
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 28),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Set up SecureLink',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 6),
            const Text(
              'Use the Add Pin QR for school setup. Use a companion invitation for normal app access.',
              style: TextStyle(color: Colors.white70, height: 1.4),
            ),
            const SizedBox(height: 14),
            if (!widget.service.isActiveProfileTrustedContact &&
                (Platform.isAndroid || Platform.isIOS)) ...[
              FilledButton.icon(
                onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(
                  builder: (_) => const WirelessPinPhoneSetup(),
                )),
                icon: const Icon(Icons.qr_code_scanner_rounded),
                label: const Text('Scan Add Pin QR'),
              ),
              const SizedBox(height: 14),
            ],
            TopLitGlassCard(
              padding: const EdgeInsets.all(16),
              child: _buildSectionAContent(),
            ),
            const SizedBox(height: 14),
            TopLitGlassCard(
              padding: const EdgeInsets.all(16),
              child: _buildSectionBContent(),
            ),
            const SizedBox(height: 14),
            DisplayModeToggleCard(service: widget.service),
          ],
        ),
      );
    }

    final bottomInset = MediaQuery.of(context).viewInsets.bottom;
    return Container(
      decoration: const BoxDecoration(
        color: MobileDesignSystem.surfaceSheet,
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
        border: Border(top: BorderSide(color: MobileDesignSystem.surfaceBorder)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: EdgeInsets.fromLTRB(20, 12, 20, 20 + bottomInset),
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
                Row(
                  children: [
                    const Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Pin & Network Setup',
                            style: TextStyle(
                              color: Colors.white,
                              fontSize: 18,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                          SizedBox(height: 2),
                          Text(
                            'Cross-network Cloudflare Tunnel & Bluetooth Pin Setup',
                            style: TextStyle(color: Colors.white54, fontSize: 11.5),
                          ),
                        ],
                      ),
                    ),
                    GestureDetector(
                      onTap: () => Navigator.pop(context),
                      child: Container(
                        width: 34,
                        height: 34,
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
                _buildSectionAContent(),
                const SizedBox(height: 20),
                _buildSectionBContent(),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Sleek 64px frosted-glass bottom navigation bar (#11151F with 1px top highlight border).
class FloatingGlassBottomNavBar extends StatelessWidget {
  final int selectedIndex;
  final ValueChanged<int> onTabSelected;
  final int incidentCount;
  final int dangerCount;

  const FloatingGlassBottomNavBar({
    super.key,
    required this.selectedIndex,
    required this.onTabSelected,
    required this.incidentCount,
    required this.dangerCount,
  });

  @override
  Widget build(BuildContext context) {
    Widget buildTab({
      required int index,
      required String label,
      required IconData icon,
      required IconData activeIcon,
      int badgeCount = 0,
      bool hasDanger = false,
    }) {
      final bool active = selectedIndex == index;
      final Color fg = active
          ? MobileDesignSystem.primaryGreenMint
          : Colors.white54;

      return Expanded(
        child: Material(
          color: Colors.transparent,
          child: InkWell(
            onTap: () => onTabSelected(index),
            borderRadius: BorderRadius.circular(12),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 7),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                mainAxisSize: MainAxisSize.min,
                children: [
                  AnimatedContainer(
                    duration: const Duration(milliseconds: 160),
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
                    decoration: BoxDecoration(
                      color: active
                          ? MobileDesignSystem.primaryGreen.withValues(alpha: 0.14)
                          : Colors.transparent,
                      borderRadius: BorderRadius.circular(14),
                      border: active
                          ? Border.all(
                              color: MobileDesignSystem.primaryGreen
                                  .withValues(alpha: 0.28),
                              width: 1,
                            )
                          : null,
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(active ? activeIcon : icon, size: 19, color: fg),
                        if (badgeCount > 0) ...[
                          const SizedBox(width: 5),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 5.5,
                              vertical: 1.5,
                            ),
                            decoration: BoxDecoration(
                              color: hasDanger
                                  ? MobileDesignSystem.statusDanger
                                  : MobileDesignSystem.warmAmber,
                              borderRadius: BorderRadius.circular(9),
                            ),
                            child: Text(
                              badgeCount > 99 ? '99+' : '$badgeCount',
                              style: MobileDesignSystem.mono(
                                fontSize: 9.5,
                                fontWeight: FontWeight.w900,
                                color: hasDanger
                                    ? Colors.white
                                    : const Color(0xFF071511),
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: active ? FontWeight.w800 : FontWeight.w600,
                      color: fg,
                      letterSpacing: 0.15,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    }

    return ClipRect(
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 18, sigmaY: 18),
        child: Container(
          decoration: BoxDecoration(
            color: MobileDesignSystem.navBarBg.withValues(alpha: 0.92),
            border: Border(
              top: BorderSide(
                color: Colors.white.withValues(alpha: 0.14),
                width: 1,
              ),
            ),
          ),
          child: SafeArea(
            top: false,
            child: SizedBox(
              height: 64,
              child: Row(
                children: [
                  buildTab(
                    index: 0,
                    label: 'Home',
                    icon: Icons.shield_outlined,
                    activeIcon: Icons.shield_rounded,
                  ),
                  buildTab(
                    index: 1,
                    label: 'Alerts',
                    icon: Icons.format_list_bulleted_rounded,
                    activeIcon: Icons.format_list_bulleted_rounded,
                    badgeCount: incidentCount,
                    hasDanger: dangerCount > 0,
                  ),
                  buildTab(
                    index: 2,
                    label: 'Setup',
                    icon: Icons.wifi_rounded,
                    activeIcon: Icons.wifi_rounded,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// 1-tap toggle between Plain-Language Parent Mode and Technical Telemetry Mode.
class DisplayModeToggleCard extends StatelessWidget {
  final MobileServerService service;
  final bool compact;

  const DisplayModeToggleCard({
    super.key,
    required this.service,
    this.compact = false,
  });

  @override
  Widget build(BuildContext context) {
    final bool plain = service.isPlainLanguageMode;
    final Color tint = plain
        ? MobileDesignSystem.primaryGreenMint
        : MobileDesignSystem.accentIndigo;

    final Widget inner = Row(
      children: [
        Container(
          width: compact ? 34 : 38,
          height: compact ? 34 : 38,
          decoration: BoxDecoration(
            color: tint.withValues(alpha: 0.14),
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: tint.withValues(alpha: 0.35)),
          ),
          child: Icon(
            plain ? Icons.family_restroom_rounded : Icons.terminal_rounded,
            color: tint,
            size: compact ? 18 : 20,
          ),
        ),
        const SizedBox(width: 11),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                plain
                    ? 'Simple display'
                    : 'Technical display',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 13.5,
                  fontWeight: FontWeight.w800,
                ),
              ),
              const SizedBox(height: 2),
              Text(
                plain
                    ? 'Plain-language status and alerts. This does not change access.'
                    : 'Show device IDs and technical diagnostics.',
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: Colors.white54,
                  fontSize: 11,
                  height: 1.25,
                ),
              ),
            ],
          ),
        ),
        const SizedBox(width: 8),
        Switch(
          value: plain,
          onChanged: (val) => service.setPlainLanguageMode(val),
          activeThumbColor: MobileDesignSystem.primaryGreenMint,
          activeTrackColor: MobileDesignSystem.primaryGreen.withValues(alpha: 0.36),
          inactiveThumbColor: Colors.white70,
          inactiveTrackColor: Colors.white12,
        ),
      ],
    );

    if (compact) {
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: MobileDesignSystem.filterTrackBg,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
        ),
        child: inner,
      );
    }

    return TopLitGlassCard(
      borderTint: plain ? MobileDesignSystem.primaryGreen : null,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      child: inner,
    );
  }
}

/// Slide-up bottom sheet for switching, adding, editing, and deleting Protected Profiles.
class ProtectedProfilesSheet extends StatefulWidget {
  final MobileServerService service;

  const ProtectedProfilesSheet({
    super.key,
    required this.service,
  });

  @override
  State<ProtectedProfilesSheet> createState() => _ProtectedProfilesSheetState();
}

class _ProtectedProfilesSheetState extends State<ProtectedProfilesSheet> {
  @override
  void initState() {
    super.initState();
    widget.service.addListener(_onServiceChanged);
  }

  @override
  void didUpdateWidget(covariant ProtectedProfilesSheet oldWidget) {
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
    super.dispose();
  }

  Color _roleColor(ProtectedProfile profile) {
    if (profile.isTrustedContact) return MobileDesignSystem.warmAmber;
    if (profile.role == 'Self') return MobileDesignSystem.primaryGreenMint;
    return MobileDesignSystem.primaryGreen;
  }

  String _pinConnectionLine(ProtectedProfile profile, bool isActive) {
    final bool plain = widget.service.isPlainLanguageMode;
    if (!isActive) {
      return plain
          ? '${profile.name}\'s Safety Pin • Saved Profile'
          : '${profile.pinId} • STANDBY';
    }
    final dev = widget.service.devices
        .where((d) => d.id.toUpperCase() == profile.pinId.toUpperCase())
        .cast<DeviceStatus?>()
        .firstWhere((_) => true, orElse: () => widget.service.primaryConnectedPin);
    final bool live = widget.service.isConnected && dev != null && dev.online;
    final bool muted =
        live && (widget.service.isPinMutedFor(dev.id) || dev.muted);
    if (!widget.service.isConnected || !live) {
      return plain
          ? '${profile.pinId} • Saving Offline'
          : '${profile.pinId} • OFFLINE';
    }
    if (muted) {
      return plain
          ? '${profile.pinId} • Mic Paused'
          : '${profile.pinId} • MIC MUTED';
    }
    return plain
        ? '${profile.pinId} • Active & Protecting'
        : '${profile.pinId} • LISTENING';
  }

  Future<void> _showProfileEditorDialog({ProtectedProfile? existing}) async {
    final bool isEditing = existing != null;
    final nameCtrl = TextEditingController(text: existing?.name ?? '');
    final pinCtrl = TextEditingController(
      text: existing?.pinId ??
          widget.service.primaryConnectedPin?.id ??
          'PIN-F360',
    );
    final urlCtrl = TextEditingController(
      text: existing?.serverUrl ?? widget.service.baseHttpUrl,
    );
    final phoneCtrl = TextEditingController(text: existing?.emergencyPhone ?? '');
    String selectedCategory = existing?.category ?? 'Student';
    String selectedRole = existing?.role ?? 'Guardian';

    final saved = await showDialog<bool>(
      context: context,
      builder: (dlgCtx) => StatefulBuilder(
        builder: (ctx, setDlgState) {
          return AlertDialog(
            backgroundColor: MobileDesignSystem.surfaceSheet,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(18),
              side: const BorderSide(color: MobileDesignSystem.surfaceBorder),
            ),
            title: Text(
              isEditing ? 'Edit Protected Profile' : 'Add Protected Profile',
              style: const TextStyle(
                color: Colors.white,
                fontSize: 17,
                fontWeight: FontWeight.w800,
              ),
            ),
            content: SizedBox(
              width: double.maxFinite,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    TextField(
                      controller: nameCtrl,
                      style: const TextStyle(color: Colors.white, fontSize: 13.5),
                      decoration: _profileInputDecoration(
                        label: 'Wearer Name',
                        hint: 'e.g., Miguel or Justin',
                      ),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'CATEGORY',
                      style: MobileDesignSystem.mono(
                        fontSize: 10,
                        color: Colors.white54,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: ProtectedProfile.categories.map((cat) {
                        final selected = selectedCategory == cat;
                        return ChoiceChip(
                          label: Text(cat),
                          selected: selected,
                          onSelected: (_) =>
                              setDlgState(() => selectedCategory = cat),
                          selectedColor: MobileDesignSystem.primaryGreen,
                          backgroundColor: MobileDesignSystem.bgDark,
                          labelStyle: TextStyle(
                            fontSize: 11.5,
                            fontWeight: FontWeight.w700,
                            color: selected
                                ? const Color(0xFF071511)
                                : Colors.white70,
                          ),
                          side: BorderSide(
                            color: selected
                                ? MobileDesignSystem.primaryGreen
                                : MobileDesignSystem.surfaceBorder,
                          ),
                        );
                      }).toList(),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'ACCESS ROLE',
                      style: MobileDesignSystem.mono(
                        fontSize: 10,
                        color: Colors.white54,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: ProtectedProfile.roles.map((r) {
                        final selected = selectedRole == r;
                        return ChoiceChip(
                          label: Text(r),
                          selected: selected,
                          onSelected: (_) => setDlgState(() => selectedRole = r),
                          selectedColor: r == 'Trusted Contact'
                              ? MobileDesignSystem.warmAmber
                              : MobileDesignSystem.primaryGreen,
                          backgroundColor: MobileDesignSystem.bgDark,
                          labelStyle: TextStyle(
                            fontSize: 11.5,
                            fontWeight: FontWeight.w700,
                            color: selected
                                ? const Color(0xFF071511)
                                : Colors.white70,
                          ),
                          side: BorderSide(
                            color: selected
                                ? (r == 'Trusted Contact'
                                    ? MobileDesignSystem.warmAmber
                                    : MobileDesignSystem.primaryGreen)
                                : MobileDesignSystem.surfaceBorder,
                          ),
                        );
                      }).toList(),
                    ),
                    if (selectedRole == 'Trusted Contact') ...[
                      const SizedBox(height: 6),
                      const Text(
                        'View-Only • Hides hardware controls and restricts feed to DANGER (8.0+) alerts only.',
                        style: TextStyle(
                          color: Color(0xFFFDE68A),
                          fontSize: 11,
                          height: 1.3,
                        ),
                      ),
                    ],
                    const SizedBox(height: 12),
                    TextField(
                      controller: pinCtrl,
                      style: MobileDesignSystem.mono(
                        fontSize: 12.5,
                        color: Colors.white,
                      ),
                      decoration: _profileInputDecoration(
                        label: 'Smart Pin ID',
                        hint: 'e.g., PIN-F360',
                      ),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: urlCtrl,
                      style: MobileDesignSystem.mono(
                        fontSize: 12,
                        color: Colors.white,
                      ),
                      decoration: _profileInputDecoration(
                        label: 'Central Server / Tunnel URL',
                        hint: 'https://<tunnel>.trycloudflare.com or http://LAN-IP:8080',
                      ),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: phoneCtrl,
                      keyboardType: TextInputType.phone,
                      style: MobileDesignSystem.mono(
                        fontSize: 12.5,
                        color: Colors.white,
                      ),
                      decoration: _profileInputDecoration(
                        label: 'Emergency Contact Phone (Optional)',
                        hint: 'Guidance / Security / Parent mobile',
                      ),
                    ),
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dlgCtx, false),
                child: const Text('Cancel', style: TextStyle(color: Colors.white60)),
              ),
              ElevatedButton(
                onPressed: () => Navigator.pop(dlgCtx, true),
                style: ElevatedButton.styleFrom(
                  backgroundColor: MobileDesignSystem.primaryGreen,
                  foregroundColor: const Color(0xFF071511),
                ),
                child: Text(
                  isEditing ? 'Save Profile' : 'Add Profile',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ),
            ],
          );
        },
      ),
    );

    if (saved == true && mounted) {
      final cleanName = nameCtrl.text.trim();
      final cleanPin = pinCtrl.text.trim();
      final cleanUrl = urlCtrl.text.trim();
      final cleanPhone = phoneCtrl.text.trim();
      if (cleanName.isNotEmpty) {
        if (isEditing) {
          await widget.service.updateProtectedProfile(
            existing.copyWith(
              name: cleanName,
              category: selectedCategory,
              role: selectedRole,
              pinId: cleanPin.isNotEmpty ? cleanPin.toUpperCase() : existing.pinId,
              serverUrl: cleanUrl.isNotEmpty ? cleanUrl : existing.serverUrl,
              emergencyPhone: cleanPhone,
            ),
          );
        } else {
          await widget.service.addProtectedProfile(
            name: cleanName,
            category: selectedCategory,
            role: selectedRole,
            pinId: cleanPin.isNotEmpty ? cleanPin : 'PIN-F360',
            serverUrl: cleanUrl.isNotEmpty ? cleanUrl : widget.service.baseHttpUrl,
            emergencyPhone: cleanPhone,
          );
        }
      }
    }

    nameCtrl.dispose();
    pinCtrl.dispose();
    urlCtrl.dispose();
    phoneCtrl.dispose();
  }

  InputDecoration _profileInputDecoration({
    required String label,
    required String hint,
  }) {
    return InputDecoration(
      labelText: label,
      labelStyle: const TextStyle(color: Colors.white60, fontSize: 12),
      hintText: hint,
      hintStyle: TextStyle(color: Colors.white.withValues(alpha: 0.3), fontSize: 11.5),
      filled: true,
      fillColor: MobileDesignSystem.bgDark,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 11),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(11),
        borderSide: const BorderSide(color: MobileDesignSystem.surfaceBorder),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(11),
        borderSide: const BorderSide(color: MobileDesignSystem.surfaceBorder),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(11),
        borderSide: const BorderSide(color: MobileDesignSystem.primaryGreen),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final profiles = widget.service.protectedProfiles;
    final activeId = widget.service.activeProfileId;

    return Container(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.of(context).size.height * 0.88,
      ),
      decoration: const BoxDecoration(
        color: MobileDesignSystem.surfaceSheet,
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
        border: Border(top: BorderSide(color: MobileDesignSystem.surfaceBorder)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(18, 10, 18, 18),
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
              const SizedBox(height: 12),
              Row(
                children: [
                  const Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Protected Profiles',
                          style: TextStyle(
                            color: Colors.white,
                            fontSize: 18,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        SizedBox(height: 2),
                        Text(
                          'Switch active Smart Pin wearer & access scope',
                          style: TextStyle(color: Colors.white54, fontSize: 11.5),
                        ),
                      ],
                    ),
                  ),
                  GestureDetector(
                    onTap: () => Navigator.pop(context),
                    child: Container(
                      width: 34,
                      height: 34,
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.08),
                        shape: BoxShape.circle,
                        border: Border.all(color: MobileDesignSystem.surfaceBorder),
                      ),
                      child: const Icon(
                        Icons.close_rounded,
                        color: Colors.white70,
                        size: 18,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              DisplayModeToggleCard(service: widget.service, compact: true),
              const SizedBox(height: 12),
              Flexible(
                child: ListView.separated(
                  shrinkWrap: true,
                  itemCount: profiles.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 10),
                  itemBuilder: (ctx, i) {
                    final profile = profiles[i];
                    final isActive = profile.id == activeId;
                    final roleColor = _roleColor(profile);
                    final connLine = _pinConnectionLine(profile, isActive);

                    return TopLitGlassCard(
                      radius: 14,
                      padding: const EdgeInsets.all(13),
                      borderTint: isActive
                          ? MobileDesignSystem.primaryGreen
                          : null,
                      showElevationShadow: false,
                      onTap: () async {
                        await widget.service.switchProfile(profile.id);
                        if (ctx.mounted) Navigator.pop(ctx);
                      },
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Container(
                                width: 8,
                                height: 8,
                                decoration: BoxDecoration(
                                  color: isActive
                                      ? MobileDesignSystem.primaryGreenMint
                                      : Colors.white24,
                                  shape: BoxShape.circle,
                                ),
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  '${profile.name} • ${profile.category}',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontSize: 14.5,
                                    fontWeight: FontWeight.w800,
                                  ),
                                ),
                              ),
                              const SizedBox(width: 6),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 7,
                                  vertical: 3,
                                ),
                                decoration: BoxDecoration(
                                  color: roleColor.withValues(alpha: 0.16),
                                  borderRadius: BorderRadius.circular(8),
                                  border: Border.all(
                                    color: roleColor.withValues(alpha: 0.45),
                                  ),
                                ),
                                child: Text(
                                  profile.roleBadgeLabel,
                                  style: MobileDesignSystem.mono(
                                    fontSize: 9.5,
                                    fontWeight: FontWeight.w800,
                                    color: roleColor,
                                  ),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 7),
                          Row(
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      connLine,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: MobileDesignSystem.mono(
                                        fontSize: 11,
                                        color: isActive
                                            ? Colors.white70
                                            : Colors.white54,
                                      ),
                                    ),
                                    const SizedBox(height: 3),
                                    Text(
                                      profile.emergencyPhone.isNotEmpty
                                          ? '${profile.hostNodeLabel} • SOS: ${profile.emergencyPhone}'
                                          : profile.hostNodeLabel,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                        color: Colors.white54,
                                        fontSize: 11,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                              IconButton(
                                onPressed: () =>
                                    _showProfileEditorDialog(existing: profile),
                                tooltip: 'Edit profile',
                                icon: const Icon(
                                  Icons.edit_outlined,
                                  size: 18,
                                  color: Colors.white60,
                                ),
                                constraints: const BoxConstraints(
                                  minWidth: 32,
                                  minHeight: 32,
                                ),
                                padding: EdgeInsets.zero,
                              ),
                              if (!isActive && profiles.length > 1)
                                IconButton(
                                  onPressed: () => widget.service
                                      .deleteProtectedProfile(profile.id),
                                  tooltip: 'Remove profile',
                                  icon: const Icon(
                                    Icons.delete_outline_rounded,
                                    size: 18,
                                    color: MobileDesignSystem.statusDanger,
                                  ),
                                  constraints: const BoxConstraints(
                                    minWidth: 32,
                                    minHeight: 32,
                                  ),
                                  padding: EdgeInsets.zero,
                                ),
                            ],
                          ),
                        ],
                      ),
                    );
                  },
                ),
              ),
              const SizedBox(height: 14),
              SizedBox(
                width: double.infinity,
                height: 46,
                child: ElevatedButton.icon(
                  onPressed: () => _showProfileEditorDialog(),
                  icon: const Icon(Icons.person_add_alt_1_rounded, size: 18),
                  label: const Text(
                    '+ Add Protected Profile',
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 13.5),
                  ),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: MobileDesignSystem.primaryGreen,
                    foregroundColor: const Color(0xFF071511),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(13),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
