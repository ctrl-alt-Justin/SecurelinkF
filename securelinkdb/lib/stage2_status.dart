import 'package:flutter/material.dart';

class Stage2Info {
  final String status; // "VERIFIED" | "SKIPPED" | "FAILED_FALLBACK"
  final String? model;
  final String? voiceTone;
  final String? contextReason;
  final String? error;

  const Stage2Info({
    required this.status,
    this.model,
    this.voiceTone,
    this.contextReason,
    this.error,
  });

  bool get isVerified => status == 'VERIFIED';
  bool get isFailedFallback => status == 'FAILED_FALLBACK';
  bool get isSkipped => !isVerified && !isFailedFallback;

  static String? _cleanText(dynamic value) {
    if (value is! String) return null;
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  factory Stage2Info.fromJson(
    Map<String, dynamic> json, {
    String defaultStatus = 'SKIPPED',
  }) {
    final nested = json['stage2'];
    final source = nested is Map<String, dynamic>
        ? nested
        : (nested is Map ? Map<String, dynamic>.from(nested) : json);

    String? rawStatus = _cleanText(source['stage2_status']) ??
        _cleanText(json['stage2_status']);
    if (rawStatus == null) {
      if (json['gemini_verified'] == true) {
        rawStatus = 'VERIFIED';
      } else if (_cleanText(json['gemini_fallback_reason']) != null) {
        rawStatus = 'FAILED_FALLBACK';
      } else {
        rawStatus = defaultStatus;
      }
    }
    rawStatus = rawStatus.toUpperCase();
    if (rawStatus != 'VERIFIED' &&
        rawStatus != 'FAILED_FALLBACK' &&
        rawStatus != 'SKIPPED') {
      rawStatus = defaultStatus;
    }

    return Stage2Info(
      status: rawStatus,
      model: _cleanText(source['stage2_model']) ??
          _cleanText(json['stage2_model']) ??
          _cleanText(json['gemini_model']),
      voiceTone: _cleanText(source['voice_tone']) ??
          _cleanText(json['voice_tone']),
      contextReason: _cleanText(source['context_reason']) ??
          _cleanText(json['context_reason']),
      error: _cleanText(source['stage2_error']) ??
          _cleanText(json['stage2_error']) ??
          _cleanText(json['gemini_fallback_reason']),
    );
  }
}

class GeminiHealthStatus {
  final bool configured;
  final bool healthy;
  final String? lastModel;
  final String lastStatus;
  final String? lastError;
  final int todayCallCount;

  const GeminiHealthStatus({
    required this.configured,
    required this.healthy,
    this.lastModel,
    required this.lastStatus,
    this.lastError,
    required this.todayCallCount,
  });

  factory GeminiHealthStatus.fromJson(Map<String, dynamic> json) {
    return GeminiHealthStatus(
      configured: json['configured'] == true,
      healthy: json['healthy'] == true,
      lastModel: Stage2Info._cleanText(json['last_model']),
      lastStatus: (json['last_status'] as String?)?.trim().toUpperCase() ?? 'READY',
      lastError: Stage2Info._cleanText(json['last_error']),
      todayCallCount: (json['today_call_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class Stage2StatusChip extends StatelessWidget {
  final Stage2Info stage2;
  final bool compact;

  const Stage2StatusChip({
    super.key,
    required this.stage2,
    this.compact = false,
  });

  @override
  Widget build(BuildContext context) {
    late final Color accent;
    late final IconData icon;
    late final String label;

    if (stage2.isVerified) {
      accent = const Color(0xFF55E2C0);
      icon = Icons.verified_rounded;
      final tonePart = stage2.voiceTone ?? 'unknown';
      final modelPart = stage2.model != null ? ' • ${stage2.model}' : '';
      label = 'AI Verified • Tone: $tonePart$modelPart';
    } else if (stage2.isFailedFallback) {
      accent = const Color(0xFFF59E0B);
      icon = Icons.warning_amber_rounded;
      final errPart = stage2.error ?? 'Unavailable';
      label = 'AI Failed (Stage 1 Fallback): $errPart';
    } else {
      accent = Colors.white54;
      icon = Icons.shield_outlined;
      label = 'Local Only (Safe)';
    }

    final fontSize = compact ? 7.8 : 9.5;
    final iconSize = compact ? 10.0 : 12.0;

    return Container(
      padding: EdgeInsets.symmetric(
        horizontal: compact ? 6 : 8,
        vertical: compact ? 2 : 4,
      ),
      decoration: BoxDecoration(
        color: stage2.isSkipped
            ? Colors.white.withValues(alpha: 0.04)
            : accent.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(compact ? 6 : 8),
        border: Border.all(
          color: stage2.isSkipped
              ? Colors.white.withValues(alpha: 0.12)
              : accent.withValues(alpha: 0.35),
          width: 0.8,
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: iconSize, color: accent),
          SizedBox(width: compact ? 4 : 5),
          Flexible(
            child: Text(
              label,
              maxLines: compact ? 1 : 2,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                color: stage2.isSkipped ? Colors.white60 : accent,
                fontSize: fontSize,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class Stage2ContextReasonBox extends StatelessWidget {
  final String? reason;
  final bool compact;

  const Stage2ContextReasonBox({
    super.key,
    required this.reason,
    this.compact = false,
  });

  @override
  Widget build(BuildContext context) {
    final text = reason?.trim();
    if (text == null || text.isEmpty) {
      return const SizedBox.shrink();
    }
    if (compact) {
      return Padding(
        padding: const EdgeInsets.only(top: 3),
        child: Text(
          text,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(
            color: const Color(0xFF55E2C0).withValues(alpha: 0.80),
            fontSize: 8.5,
          ),
        ),
      );
    }
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: 8),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: const Color(0xFF55E2C0).withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: const Color(0xFF55E2C0).withValues(alpha: 0.20),
          width: 0.8,
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Padding(
            padding: EdgeInsets.only(top: 1),
            child: Icon(
              Icons.psychology_alt_rounded,
              size: 13,
              color: Color(0xFF55E2C0),
            ),
          ),
          const SizedBox(width: 7),
          Expanded(
            child: Text(
              text,
              style: TextStyle(
                color: Colors.white.withValues(alpha: 0.86),
                fontSize: 11,
                height: 1.35,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class GeminiHealthPill extends StatelessWidget {
  final GeminiHealthStatus? health;

  const GeminiHealthPill({super.key, required this.health});

  @override
  Widget build(BuildContext context) {
    final current = health;
    if (current == null) {
      return const SizedBox.shrink();
    }

    late final Color accent;
    late final IconData icon;
    late final String label;

    if (!current.configured) {
      accent = Colors.white54;
      icon = Icons.cloud_off_rounded;
      label = 'AI Local Only';
    } else if (current.lastStatus == 'FAILED_FALLBACK' || !current.healthy) {
      accent = const Color(0xFFF59E0B);
      icon = Icons.warning_amber_rounded;
      label = 'AI Failing (${current.todayCallCount})';
    } else {
      accent = const Color(0xFF55E2C0);
      icon = Icons.auto_awesome_rounded;
      label = 'AI Healthy • ${current.todayCallCount} today';
    }

    final modelText = current.lastModel ?? 'none yet';
    final errorText = current.lastError != null ? '\nLast error: ${current.lastError}' : '';
    final tooltipMessage =
        'Stage 2 Gemini Status: ${current.lastStatus}\n'
        'Last model: $modelText\n'
        'Today calls: ${current.todayCallCount}$errorText';

    return Tooltip(
      message: tooltipMessage,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
        decoration: BoxDecoration(
          color: accent.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(9),
          border: Border.all(color: accent.withValues(alpha: 0.25)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 12, color: accent),
            const SizedBox(width: 5),
            Text(
              label,
              style: TextStyle(
                color: current.configured ? accent : Colors.white60,
                fontSize: 10,
                fontWeight: FontWeight.w700,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
