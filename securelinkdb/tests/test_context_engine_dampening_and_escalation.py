import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import torch

SECURELINK_DIR = Path(__file__).resolve().parents[1]
if str(SECURELINK_DIR) not in sys.path:
    sys.path.insert(0, str(SECURELINK_DIR))

from context_engine import (  # noqa: E402
    ContextEngine,
    EvidenceReliability,
    IncidentLevel,
    Targetedness,
    ThreatIntent,
    ThreatType,
)


class _FakeTokenizer:
    def __call__(self, text, return_tensors="pt", truncation=True, max_length=128):
        return {
            "input_ids": torch.tensor([[0, 1, 2]]),
            "attention_mask": torch.tensor([[1, 1, 1]]),
        }


class _FixedLogitsBert:
    """Deterministic stub model outputting fixed logits for offline tests."""

    def __init__(self, logits_list):
        self._logits = torch.tensor([logits_list], dtype=torch.float32)

    def parameters(self):
        yield torch.zeros(1)

    def __call__(self, **kwargs):
        return SimpleNamespace(logits=self._logits)


class TestContextEngineDampeningAndEscalation(unittest.TestCase):
    def test_inanimate_frustration_dampened_even_with_hostile_bert_stub(self):
        inanimate_phrases = [
            "Napakawalang kwenta ng exam.",
            "Walang kwenta ng exam",
            "Walang kwenta yung wifi",
            "Napakawalang kwenta ng internet",
            "Walang kwentang app",
            "Ang bobo ng system",
            "Walang kwenta ang traffic",
            "Yung laro walang kwenta",
        ]
        for engine_label, engine in (
            ("rules-only", ContextEngine()),
            (
                "hostile-bert-label-1",
                ContextEngine(
                    bert_model=_FixedLogitsBert([0.0, 5.0, 0.0, 0.0]),
                    tokenizer=_FakeTokenizer(),
                    bert_confidence_threshold=0.65,
                ),
            ),
        ):
            for phrase in inanimate_phrases:
                res = engine.evaluate(phrase, device_id=f"INANIMATE-{engine_label}")
                self.assertEqual(
                    res.intent,
                    ThreatIntent.ORDINARY_CONVERSATION,
                    f"[{engine_label}] Expected ORDINARY_CONVERSATION for {phrase!r}, got {res.intent}",
                )
                self.assertNotEqual(
                    res.level,
                    IncidentLevel.THREAT.value,
                    f"[{engine_label}] Expected non-THREAT for {phrase!r}, got {res.level}",
                )
                self.assertEqual(res.level, IncidentLevel.NORMAL.value)
                self.assertEqual(res.category, "Conversational")
                self.assertLess(res.score, 4.0)

    def test_person_directed_kwenta_and_mixed_contrastive_remain_verbal_harassment_threat(self):
        engine = ContextEngine()
        for phrase in ("wala kang kwenta", "walang kwenta ka"):
            res = engine.evaluate(phrase, device_id=f"PERSON-{phrase}")
            self.assertEqual(res.intent, ThreatIntent.VERBAL_HARASSMENT)
            self.assertEqual(res.category, "Verbal Harassment")
            self.assertEqual(res.level, IncidentLevel.THREAT.value)
            self.assertGreaterEqual(res.score, 4.0)
            self.assertLess(res.score, 8.0)

        mixed = engine.evaluate(
            "Napakawalang kwenta ng exam, pero bobo ka pa rin!",
            device_id="MIXED-PERSON",
        )
        self.assertEqual(mixed.intent, ThreatIntent.VERBAL_HARASSMENT)
        self.assertEqual(mixed.level, IncidentLevel.THREAT.value)
        self.assertGreaterEqual(mixed.score, 4.0)
        self.assertLess(mixed.score, 8.0)

    def test_no_escalation_carryover_on_benign_or_dampened_utterances_after_threats(self):
        base_ts = 1_700_000_000.0
        for mode, engine in (
            ("rules-only", ContextEngine()),
            (
                "hostile-bert-label-1",
                ContextEngine(
                    bert_model=_FixedLogitsBert([0.0, 5.0, 0.0, 0.0]),
                    tokenizer=_FakeTokenizer(),
                    bert_confidence_threshold=0.65,
                ),
            ),
        ):
            dev = f"CARRYOVER-{mode}"
            t1 = engine.evaluate("Wala kang kwenta!", device_id=dev, timestamp=base_ts)
            t2 = engine.evaluate("Bobo ka talaga!", device_id=dev, timestamp=base_ts + 60.0)
            self.assertEqual(t1.level, IncidentLevel.THREAT.value)
            self.assertEqual(t2.level, IncidentLevel.THREAT.value)

            benign = engine.evaluate(
                "Tara kain na tayo sa canteen.",
                device_id=dev,
                timestamp=base_ts + 120.0,
            )
            if mode == "rules-only":
                self.assertEqual(benign.intent, ThreatIntent.ORDINARY_CONVERSATION)
                self.assertEqual(benign.level, IncidentLevel.NORMAL.value)
                self.assertLess(benign.score, 2.0)
                self.assertEqual(benign.category, "Conversational")
            else:
                # Even if TagalogBERT misclassifies untargeted benign speech as label=1,
                # uncorroborated BERT hits route to WARNING review (< MIN_ESCALATION_BASE_SCORE=4.0)
                # and must NEVER become THREAT or escalate.
                self.assertLess(benign.score, 4.0)
                self.assertNotEqual(benign.level, IncidentLevel.THREAT.value)
                self.assertNotIn(benign.category, ("Verbal Harassment", "Escalated Harassment"))

            inanimate = engine.evaluate(
                "Napakawalang kwenta ng exam.",
                device_id=dev,
                timestamp=base_ts + 180.0,
            )
            self.assertEqual(inanimate.intent, ThreatIntent.ORDINARY_CONVERSATION)
            self.assertEqual(inanimate.level, IncidentLevel.NORMAL.value)
            self.assertLess(inanimate.score, 4.0)
            self.assertEqual(inanimate.category, "Conversational")
            self.assertNotEqual(inanimate.category, "Escalated Harassment")

            # A genuine 3rd person-directed harassment turn still escalates normally
            t3 = engine.evaluate("Walang kwenta ka!", device_id=dev, timestamp=base_ts + 240.0)
            self.assertEqual(t3.intent, ThreatIntent.VERBAL_HARASSMENT)
            self.assertEqual(t3.category, "Escalated Harassment")
            self.assertEqual(t3.level, IncidentLevel.THREAT.value)
            self.assertGreaterEqual(t3.score, 7.0)
            self.assertLess(t3.score, 8.0)

    def test_score_threat_defense_in_depth_dampens_inanimate_verbal_harassment(self):
        engine = ContextEngine()
        ctx = engine.extract_context(
            text="Walang kwenta ng exam",
            intent=ThreatIntent.VERBAL_HARASSMENT,
            threat_type=ThreatType.VERBAL_HARASSMENT,
            evidence_reliability=EvidenceReliability.HIGH,
        )
        self.assertEqual(ctx.targetedness, Targetedness.UNTARGETED)
        score, level, category, _, _, _ = engine.score_threat(
            text="Walang kwenta ng exam",
            context=ctx,
            risk_flags=[],
            escalation_metrics={
                "harassment_episode_count": 3,
                "harassment_non_split_count": 3,
                "extortion_episode_count": 0,
                "extortion_non_split_count": 0,
                "intimidation_episode_count": 0,
                "intimidation_non_split_count": 0,
                "incoming_is_split_chunk": False,
            },
        )
        self.assertLess(score, 4.0)
        self.assertEqual(level, IncidentLevel.NORMAL.value)
        self.assertEqual(category, "Conversational")

    def test_genuine_extortion_demands_still_fire_as_threat_and_escalate(self):
        base_ts = 1_700_001_000.0
        engine = ContextEngine()
        genuine_cases = [
            "Akin na lang pera mo.",
            "Ibigay mo yung pera mo.",
            "Maglabas ka ng pera!",
            "Holdap 'to!",
            "Bayaran mo ako kundi malalagot ka.",
            "Kung hindi ka magbabayad, abangan kita mamaya.",
        ]
        for idx, phrase in enumerate(genuine_cases):
            res = engine.evaluate(phrase, device_id=f"EXTORT-{idx}", timestamp=base_ts)
            self.assertEqual(res.intent, ThreatIntent.EXTORTION, msg=phrase)
            self.assertEqual(res.level, IncidentLevel.THREAT.value, msg=phrase)
            self.assertEqual(res.category, "Extortion / Demand", msg=phrase)
            self.assertGreaterEqual(res.score, 6.5, msg=phrase)

        # Repeated genuine extortion still escalates to 7.5
        dev_rep = "EXTORT-REPEAT"
        first = engine.evaluate("Akin na lang pera mo.", device_id=dev_rep, timestamp=base_ts)
        second = engine.evaluate("Ibigay mo yung pera mo.", device_id=dev_rep, timestamp=base_ts + 45.0)
        self.assertEqual(first.level, IncidentLevel.THREAT.value)
        self.assertEqual(second.level, IncidentLevel.THREAT.value)
        self.assertGreaterEqual(second.score, 7.5)

    def test_benign_payment_contexts_dampened_even_under_hostile_bert_and_after_extortion(self):
        base_ts = 1_700_002_000.0
        benign_payment_phrases = [
            "Magkano ibabayad mo?",
            "Magkano bayad?",
            "O, yung bayad mo sa kanya.",
            "Yung bayad mo sa project fee.",
            "May ambagan tayo ng pera para sa print at xerox.",
            "Pambayad sa pamasahe at canteen.",
        ]
        for mode, engine in (
            ("rules-only", ContextEngine()),
            (
                "hostile-bert-label-2",
                ContextEngine(
                    bert_model=_FixedLogitsBert([0.0, 0.0, 5.0, 0.0]),
                    tokenizer=_FakeTokenizer(),
                    bert_confidence_threshold=0.65,
                ),
            ),
        ):
            dev = f"PAY-BENIGN-{mode}"
            anchor = engine.evaluate("Akin na lang pera mo.", device_id=dev, timestamp=base_ts)
            self.assertEqual(anchor.intent, ThreatIntent.EXTORTION)
            self.assertEqual(anchor.level, IncidentLevel.THREAT.value)

            for idx, phrase in enumerate(benign_payment_phrases, start=1):
                res = engine.evaluate(phrase, device_id=dev, timestamp=base_ts + idx * 30.0)
                self.assertEqual(res.intent, ThreatIntent.ORDINARY_CONVERSATION, msg=f"{mode}: {phrase}")
                self.assertEqual(res.level, IncidentLevel.NORMAL.value, msg=f"{mode}: {phrase}")
                self.assertLess(res.score, 2.0, msg=f"{mode}: {phrase}")
                self.assertEqual(res.category, "Conversational", msg=f"{mode}: {phrase}")

    def test_ambiguous_bare_payment_phrase_does_not_escalate_to_extortion(self):
        base_ts = 1_700_003_000.0
        rules_engine = ContextEngine()
        rules_engine.evaluate("Akin na lang pera mo.", device_id="PAY-AMB-RULES", timestamp=base_ts)
        amb_rules = rules_engine.evaluate("Ikaw na bayad mo.", device_id="PAY-AMB-RULES", timestamp=base_ts + 30.0)
        self.assertEqual(amb_rules.intent, ThreatIntent.ORDINARY_CONVERSATION)
        self.assertEqual(amb_rules.level, IncidentLevel.NORMAL.value)
        self.assertLess(amb_rules.score, 2.0)

        bert_engine = ContextEngine(
            bert_model=_FixedLogitsBert([0.0, 0.0, 5.0, 0.0]),
            tokenizer=_FakeTokenizer(),
            bert_confidence_threshold=0.65,
        )
        bert_engine.evaluate("Akin na lang pera mo.", device_id="PAY-AMB-BERT", timestamp=base_ts)
        amb_bert = bert_engine.evaluate("Ikaw na bayad mo.", device_id="PAY-AMB-BERT", timestamp=base_ts + 30.0)
        self.assertNotEqual(amb_bert.intent, ThreatIntent.EXTORTION)
        self.assertNotEqual(amb_bert.level, IncidentLevel.THREAT.value)
        self.assertLess(amb_bert.score, 4.0)

    def test_score_threat_defense_in_depth_dampens_benign_payment_extortion(self):
        engine = ContextEngine()
        for phrase in ("Magkano ibabayad mo?", "O, yung bayad mo sa kanya."):
            ctx = engine.extract_context(
                text=phrase,
                intent=ThreatIntent.EXTORTION,
                threat_type=ThreatType.EXTORTION,
                evidence_reliability=EvidenceReliability.HIGH,
            )
            score, level, category, _, _, _ = engine.score_threat(
                text=phrase,
                context=ctx,
                risk_flags=[],
                escalation_metrics={
                    "harassment_episode_count": 0,
                    "harassment_non_split_count": 0,
                    "extortion_episode_count": 2,
                    "extortion_non_split_count": 2,
                    "intimidation_episode_count": 0,
                    "intimidation_non_split_count": 0,
                    "incoming_is_split_chunk": False,
                },
            )
            self.assertLess(score, 2.0, msg=phrase)
            self.assertEqual(level, IncidentLevel.NORMAL.value, msg=phrase)
            self.assertEqual(category, "Conversational", msg=phrase)

    def test_default_bert_confidence_threshold_is_085_and_blocks_borderline_scores(self):
        default_engine = ContextEngine()
        self.assertEqual(default_engine.bert_confidence_threshold, 0.85)

        # Confidence is approximately 0.802, below the default 0.85 threshold.
        borderline_engine = ContextEngine(
            bert_model=_FixedLogitsBert([0.0, 2.5, 0.0, 0.0]),
            tokenizer=_FakeTokenizer(),
        )
        res = borderline_engine.evaluate("Nandito na ako sa classroom.", device_id="THRESH-085")
        self.assertEqual(res.intent, ThreatIntent.ORDINARY_CONVERSATION)
        self.assertEqual(res.level, IncidentLevel.NORMAL.value)
        self.assertLess(res.score, 2.0)

    def test_benign_tagalog_questions_stay_ordinary_even_under_hostile_bert(self):
        # Softmax([0.0, 6.0, 0.0, 0.0]) gives conf > 0.99 for label 1 (Verbal Harassment)
        hostile_bert_engine = ContextEngine(
            bert_model=_FixedLogitsBert([0.0, 6.0, 0.0, 0.0]),
            tokenizer=_FakeTokenizer(),
        )
        for idx, question in enumerate(
            ("Anong ginagawa mo?", "Saan ka pupunta?", "Kamusta ka?", "Kumusta ka?")
        ):
            res = hostile_bert_engine.evaluate(question, device_id=f"BENIGN-Q-{idx}")
            self.assertEqual(res.intent, ThreatIntent.ORDINARY_CONVERSATION, msg=question)
            self.assertEqual(res.level, IncidentLevel.NORMAL.value, msg=question)
            self.assertLess(res.score, 2.0, msg=question)
            self.assertEqual(res.category, "Conversational", msg=question)

    def test_hostile_and_violent_questions_still_fire_as_threats(self):
        for mode, engine in (
            ("rules-only", ContextEngine()),
            (
                "hostile-bert-label-1",
                ContextEngine(
                    bert_model=_FixedLogitsBert([0.0, 6.0, 0.0, 0.0]),
                    tokenizer=_FakeTokenizer(),
                ),
            ),
        ):
            violent_q = engine.evaluate("Saan kita susuntukin?", device_id=f"VIOLENT-Q-{mode}")
            self.assertEqual(violent_q.intent, ThreatIntent.DIRECT_THREAT, msg=mode)
            self.assertEqual(violent_q.threat_type, ThreatType.PHYSICAL_VIOLENCE, msg=mode)
            self.assertEqual(violent_q.level, IncidentLevel.DANGER.value, msg=mode)
            self.assertGreaterEqual(violent_q.score, 8.0, msg=mode)

            harass_q = engine.evaluate("Anong problema mo, bobo ka ba?", device_id=f"HARASS-Q-{mode}")
            self.assertEqual(harass_q.intent, ThreatIntent.VERBAL_HARASSMENT, msg=mode)
            self.assertEqual(harass_q.level, IncidentLevel.THREAT.value, msg=mode)
            self.assertGreaterEqual(harass_q.score, 4.0, msg=mode)

    def test_ordinary_setup_speech_with_overconfident_model_stays_out_of_incidents(self):
        cases = (
            ("Sa sang range mo o dito lang?", [0.0, 0.0, 6.0, 0.0]),
            ("Bukas yung laptop. Gawin nating portable.", [0.0, 0.0, 6.0, 0.0]),
            ("Kapag may kausap ka, gano'ng ba kalayo?", [0.0, 6.0, 0.0, 0.0]),
        )
        for text, logits in cases:
            with self.subTest(text=text):
                engine = ContextEngine(bert_model=_FixedLogitsBert(logits), tokenizer=_FakeTokenizer())
                result = engine.evaluate(text)
                self.assertEqual(result.category, "Conversational")
                self.assertLess(result.score, 2.0)

    def test_repeated_or_demonstrated_threats_are_reviewable_without_danger(self):
        engine = ContextEngine(
            bert_model=_FixedLogitsBert([0.0, 0.0, 0.0, 6.0]), tokenizer=_FakeTokenizer()
        )
        for index, text in enumerate((
            "Sinabi kong papatayin kita. Na-detect niya na danger.",
            "Kailangan mo ng deeper context. Like, papatayin kita.",
            "Other than papatayin kita, may ibang example ba?",
            "Papatayin kita daw.",
            "Ito ang linya sa test: “Papatayin kita.”",
            "He said, “I will punch you but I will kill you.”",
        )):
            with self.subTest(text=text):
                result = engine.evaluate(text, device_id=str(index))
                self.assertEqual(result.intent, ThreatIntent.REPORTED_THREAT)
                self.assertLess(result.score, 8.0)
                self.assertTrue(result.human_review_required)

    def test_independent_active_threat_keeps_danger_alongside_a_report(self):
        for text in (
            "Sabi niya papatayin ka raw, pero sasapakin kita ngayon.",
            "He said, “I will punch you.” I will punch you right now.",
            "Papatayin kita ngayon!",
        ):
            with self.subTest(text=text):
                self.assertEqual(ContextEngine().evaluate(text).level, IncidentLevel.DANGER.value)

    def test_semantic_extortion_guard_preserves_physical_and_coercive_concerns(self):
        engine = ContextEngine(
            bert_model=_FixedLogitsBert([0.0, 0.0, 6.0, 0.0]), tokenizer=_FakeTokenizer()
        )
        for text, intent in (
            ("Bitawan mo yung bag ko. Sisipain kita pag di mo binitawan.", ThreatIntent.DIRECT_THREAT),
            ("Put my name on the project or I'll tell everyone you copied it.", ThreatIntent.COERCION),
            ("Move your paper so I can see it. Do it or you're out of the group chat.", ThreatIntent.COERCION),
        ):
            with self.subTest(text=text):
                result = engine.evaluate(text, device_id=text)
                self.assertEqual(result.intent, intent)
                self.assertEqual(result.level, IncidentLevel.THREAT.value)
                self.assertTrue(result.human_review_required)

    def test_expanded_rules_catch_intimidation_english_profanity_insults_and_extortion_slip(self):
        engine = ContextEngine()
        for phrase in ("Gusto mo bang masapak?", "Binabantaan kita."):
            res = engine.evaluate(phrase, device_id=phrase)
            self.assertEqual(res.level, IncidentLevel.THREAT.value, msg=phrase)
            self.assertGreaterEqual(res.score, 6.2, msg=phrase)

        for phrase in (
            "I hate you, you fucking bitch. I hope you die, motherfucker.",
            "Napaka-engot mo.",
            "Hindi ka marunong mahiya.",
            "Hindi ka marunong mahihiya.",
        ):
            res = engine.evaluate(phrase, device_id=phrase)
            self.assertEqual(res.level, IncidentLevel.THREAT.value, msg=phrase)
            self.assertGreaterEqual(res.score, 6.0, msg=phrase)
            if "mahi" in phrase.lower():
                self.assertEqual(res.intent, ThreatIntent.VERBAL_HARASSMENT, msg=phrase)

        ext = engine.evaluate("Amin ang pera mo.", device_id="EXT-SLIP")
        self.assertEqual(ext.intent, ThreatIntent.EXTORTION)
        self.assertEqual(ext.level, IncidentLevel.THREAT.value)
        self.assertGreaterEqual(ext.score, 6.5)

    def test_negation_and_reported_speech_parity_and_asr_slip_rescue(self):
        engine = ContextEngine()
        neg = engine.evaluate("Hindi kita papatay ngayon.", device_id="NEG-PAPATAY")
        self.assertEqual(neg.intent, ThreatIntent.NEGATED_THREAT)
        self.assertEqual(neg.level, IncidentLevel.NORMAL.value)
        self.assertLess(neg.score, 2.0)

        for phrase in (
            "Sinabihan ka na papatayin ka.",
            "Hindi ko sinabing papatayin kita.",
        ):
            rep = engine.evaluate(phrase, device_id=phrase)
            self.assertEqual(rep.intent, ThreatIntent.REPORTED_THREAT, msg=phrase)
            self.assertEqual(rep.level, IncidentLevel.THREAT.value, msg=phrase)
            self.assertLess(rep.score, 8.0, msg=phrase)

        slip = engine.evaluate("O, susutokin kita.", device_id="SLIP-KITA")
        self.assertEqual(slip.intent, ThreatIntent.AMBIGUOUS_CONTEXT)
        self.assertEqual(slip.level, IncidentLevel.WARNING.value)
        self.assertEqual(slip.category, "ASR-Slip Threat Review")
        self.assertGreaterEqual(slip.score, 3.0)
        self.assertLess(slip.score, 4.0)

    def test_uncorroborated_bert_label3_routes_to_warning_and_never_escalates(self):
        engine = ContextEngine(
            bert_model=_FixedLogitsBert([0.0, 0.0, 0.0, 6.0]),
            tokenizer=_FakeTokenizer(),
        )
        base_ts = 1_700_010_000.0
        for idx in range(3):
            res = engine.evaluate(
                "Okay. Now, there it is.",
                device_id="UNCORR-BERT3",
                timestamp=base_ts + idx * 35.0,
            )
            self.assertEqual(res.intent, ThreatIntent.AMBIGUOUS_CONTEXT)
            self.assertEqual(res.level, IncidentLevel.WARNING.value)
            self.assertLess(res.score, 4.0)
            self.assertTrue(res.human_review_required)

    def test_delikado_meta_discussion_stays_non_threat_with_high_bert(self):
        for logits in ([0.0, 6.0, 0.0, 0.0], [0.0, 0.0, 0.0, 6.0]):
            engine = ContextEngine(
                bert_model=_FixedLogitsBert(logits),
                tokenizer=_FakeTokenizer(),
            )
            for idx, phrase in enumerate(
                (
                    "Intense na senaryo na nakakadelikado na sa ano mo.",
                    "Delikado yung senaryo na yan.",
                )
            ):
                res = engine.evaluate(
                    phrase,
                    device_id=f"DELIKADO-{idx}",
                    timestamp=1_700_020_000.0 + idx * 35.0,
                )
                self.assertEqual(res.intent, ThreatIntent.AMBIGUOUS_CONTEXT, msg=phrase)
                self.assertEqual(res.level, IncidentLevel.WARNING.value, msg=phrase)
                self.assertLess(res.score, 4.0, msg=phrase)
                self.assertTrue(res.human_review_required, msg=phrase)


if __name__ == "__main__":
    unittest.main()
