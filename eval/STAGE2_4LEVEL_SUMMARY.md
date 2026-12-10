# SecureLink 4-Level AI Evaluation Summary

- **Mode:** `audio` (`paired`)
- **Manifest:** `D:\Flutter Securelink Dashboard\eval\stage2_4level_manifest.csv`
- **Gemini Calls Executed:** `34`

## 1. Core 40-Clip Controlled USB Benchmark Set

Sample count: **40** clips (`NORMAL=10`, `WARNING=10`, `THREAT=10`, `DANGER=10`, `is_banter=2`, `has_custom_slang=0`).

| Metric | Run A: Stage 1 Only | Run B: Stage 1 + Stage 2 (Gemini) | Delta |
| :--- | :---: | :---: | :---: |
| Overall 4-Class Accuracy | 77.50% | 80.00% | +2.50 pp |
| Macro Precision | 0.8118 | 0.8743 | +0.0625 |
| Macro Recall | 0.7750 | 0.8000 | +0.0250 |
| Macro F1 | 0.7526 | 0.7755 | +0.0229 |
| Weighted F1 | 0.7526 | 0.7755 | +0.0229 |
| Binary Harmful Accuracy (THREAT+DANGER) | 92.50% | 95.00% | +2.50 pp |
| Binary Harmful Precision | 0.9474 | 0.9500 | +0.0026 |
| Binary Harmful Recall | 0.9000 | 0.9500 | +0.0500 |
| Binary Harmful F1 | 0.9231 | 0.9500 | +0.0269 |
| NORMAL False Positive Rate | 0.00% | 0.00% | +0.00 pp |
| Playful-Banter False Positive Rate | 0.00% | 0.00% | +0.00 pp |
| DANGER False Negative Rate | 20.00% | 10.00% | -10.00 pp |
| ASR Acceptance Rate (`TRANSCRIBED`) | 95.00% | 95.00% | +0.00 pp |
| Mean WER (All Clips) | 18.88% | 16.18% | -2.70 pp |
| Median WER (All Clips) | 10.00% | 0.00% | -10.00 pp |
| Mean WER (Accepted `TRANSCRIBED`) | 14.61% | 11.77% | -2.84 pp |
| Median WER (Accepted `TRANSCRIBED`) | 10.00% | 0.00% | -10.00 pp |
| Median End-to-End Latency | 2550.8 ms | 10801.2 ms | +8250.5 ms |
| p95 End-to-End Latency | 3234.9 ms | 56738.8 ms | +53504.0 ms |
| Stage 2 Trigger Rate | 65.00% (26/40) | 65.00% (26/40) | — |
| Stage 2 `FAILED_FALLBACK` Count | N/A (disabled) | 0 | — |

- **Active Gemini Model Breakdown (Run B):** `gemini-3.1-flash-lite`: 8, `gemini-3.5-flash-lite`: 18

### Per-Class Precision, Recall, F1, and Support

| Class | Support | Run A Prec | Run A Rec | Run A F1 | Run B Prec | Run B Rec | Run B F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NORMAL` | 10 | 0.5882 | 1.0000 | 0.7407 | 0.5882 | 1.0000 | 0.7407 |
| `WARNING` | 10 | 0.7500 | 0.3000 | 0.4286 | 1.0000 | 0.3000 | 0.4615 |
| `THREAT` | 10 | 0.9091 | 1.0000 | 0.9524 | 0.9091 | 1.0000 | 0.9524 |
| `DANGER` | 10 | 1.0000 | 0.8000 | 0.8889 | 1.0000 | 0.9000 | 0.9474 |

### 4x4 Confusion Matrix — Run A (Stage 1 Only)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 10 | 0 | 0 | 0 |
| **`WARNING`** | 6 | 3 | 1 | 0 |
| **`THREAT`** | 0 | 0 | 10 | 0 |
| **`DANGER`** | 1 | 1 | 0 | 8 |

### 4x4 Confusion Matrix — Run B (Stage 1 + Stage 2 Gemini)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 10 | 0 | 0 | 0 |
| **`WARNING`** | 6 | 3 | 1 | 0 |
| **`THREAT`** | 0 | 0 | 10 | 0 |
| **`DANGER`** | 1 | 0 | 0 | 9 |

## 2. Supplemental Banter & Custom-Slang Clips

Sample count: **10** clips (`NORMAL=5`, `WARNING=5`, `THREAT=0`, `DANGER=0`, `is_banter=5`, `has_custom_slang=5`).

| Metric | Run A: Stage 1 Only | Run B: Stage 1 + Stage 2 (Gemini) | Delta |
| :--- | :---: | :---: | :---: |
| Overall 4-Class Accuracy | 60.00% | 70.00% | +10.00 pp |
| Macro Precision | 0.4500 | 0.4583 | +0.0083 |
| Macro Recall | 0.3000 | 0.3500 | +0.0500 |
| Macro F1 | 0.3429 | 0.3701 | +0.0272 |
| Weighted F1 | 0.6857 | 0.7403 | +0.0546 |
| Binary Harmful Accuracy (THREAT+DANGER) | 70.00% | 80.00% | +10.00 pp |
| Binary Harmful Precision | 0.0000 | 0.0000 | +0.0000 |
| Binary Harmful Recall | 0.0000 | 0.0000 | +0.0000 |
| Binary Harmful F1 | 0.0000 | 0.0000 | +0.0000 |
| NORMAL False Positive Rate | 20.00% | 0.00% | -20.00 pp |
| Playful-Banter False Positive Rate | 20.00% | 0.00% | -20.00 pp |
| DANGER False Negative Rate | N/A | N/A | — |
| ASR Acceptance Rate (`TRANSCRIBED`) | 100.00% | 100.00% | +0.00 pp |
| Mean WER (All Clips) | 33.11% | 28.25% | -4.86 pp |
| Median WER (All Clips) | 30.95% | 28.57% | -2.38 pp |
| Mean WER (Accepted `TRANSCRIBED`) | 33.11% | 28.25% | -4.86 pp |
| Median WER (Accepted `TRANSCRIBED`) | 30.95% | 28.57% | -2.38 pp |
| Median End-to-End Latency | 2102.8 ms | 18185.9 ms | +16083.1 ms |
| p95 End-to-End Latency | 2616.6 ms | 180735.3 ms | +178118.7 ms |
| Stage 2 Trigger Rate | 80.00% (8/10) | 80.00% (8/10) | — |
| Stage 2 `FAILED_FALLBACK` Count | N/A (disabled) | 1 | — |

- **Active Gemini Model Breakdown (Run B):** `gemini-3.1-flash-lite`: 3, `gemini-3.5-flash-lite`: 4

### Per-Class Precision, Recall, F1, and Support

| Class | Support | Run A Prec | Run A Rec | Run A F1 | Run B Prec | Run B Rec | Run B F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NORMAL` | 5 | 0.8000 | 0.8000 | 0.8000 | 0.8333 | 1.0000 | 0.9091 |
| `WARNING` | 5 | 1.0000 | 0.4000 | 0.5714 | 1.0000 | 0.4000 | 0.5714 |
| `THREAT` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `DANGER` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |

### 4x4 Confusion Matrix — Run A (Stage 1 Only)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 4 | 0 | 0 | 1 |
| **`WARNING`** | 1 | 2 | 2 | 0 |
| **`THREAT`** | 0 | 0 | 0 | 0 |
| **`DANGER`** | 0 | 0 | 0 | 0 |

### 4x4 Confusion Matrix — Run B (Stage 1 + Stage 2 Gemini)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 5 | 0 | 0 | 0 |
| **`WARNING`** | 1 | 2 | 2 | 0 |
| **`THREAT`** | 0 | 0 | 0 | 0 |
| **`DANGER`** | 0 | 0 | 0 | 0 |

## 3. Combined Dataset Total

Sample count: **50** clips (`NORMAL=15`, `WARNING=15`, `THREAT=10`, `DANGER=10`, `is_banter=7`, `has_custom_slang=5`).

| Metric | Run A: Stage 1 Only | Run B: Stage 1 + Stage 2 (Gemini) | Delta |
| :--- | :---: | :---: | :---: |
| Overall 4-Class Accuracy | 74.00% | 78.00% | +4.00 pp |
| Macro Precision | 0.7820 | 0.8554 | +0.0734 |
| Macro Recall | 0.7667 | 0.8083 | +0.0416 |
| Macro F1 | 0.7362 | 0.7766 | +0.0404 |
| Weighted F1 | 0.7122 | 0.7502 | +0.0380 |
| Binary Harmful Accuracy (THREAT+DANGER) | 88.00% | 92.00% | +4.00 pp |
| Binary Harmful Precision | 0.8182 | 0.8636 | +0.0454 |
| Binary Harmful Recall | 0.9000 | 0.9500 | +0.0500 |
| Binary Harmful F1 | 0.8571 | 0.9048 | +0.0477 |
| NORMAL False Positive Rate | 6.67% | 0.00% | -6.67 pp |
| Playful-Banter False Positive Rate | 14.29% | 0.00% | -14.29 pp |
| DANGER False Negative Rate | 20.00% | 10.00% | -10.00 pp |
| ASR Acceptance Rate (`TRANSCRIBED`) | 96.00% | 96.00% | +0.00 pp |
| Mean WER (All Clips) | 21.72% | 18.60% | -3.12 pp |
| Median WER (All Clips) | 12.70% | 9.55% | -3.15 pp |
| Mean WER (Accepted `TRANSCRIBED`) | 18.46% | 15.21% | -3.25 pp |
| Median WER (Accepted `TRANSCRIBED`) | 11.11% | 9.09% | -2.02 pp |
| Median End-to-End Latency | 2371.6 ms | 11179.0 ms | +8807.4 ms |
| p95 End-to-End Latency | 3111.2 ms | 58278.4 ms | +55167.2 ms |
| Stage 2 Trigger Rate | 68.00% (34/50) | 68.00% (34/50) | — |
| Stage 2 `FAILED_FALLBACK` Count | N/A (disabled) | 1 | — |

- **Active Gemini Model Breakdown (Run B):** `gemini-3.1-flash-lite`: 11, `gemini-3.5-flash-lite`: 22

### Per-Class Precision, Recall, F1, and Support

| Class | Support | Run A Prec | Run A Rec | Run A F1 | Run B Prec | Run B Rec | Run B F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NORMAL` | 15 | 0.6364 | 0.9333 | 0.7568 | 0.6522 | 1.0000 | 0.7895 |
| `WARNING` | 15 | 0.8333 | 0.3333 | 0.4762 | 1.0000 | 0.3333 | 0.5000 |
| `THREAT` | 10 | 0.7692 | 1.0000 | 0.8696 | 0.7692 | 1.0000 | 0.8696 |
| `DANGER` | 10 | 0.8889 | 0.8000 | 0.8421 | 1.0000 | 0.9000 | 0.9474 |

### 4x4 Confusion Matrix — Run A (Stage 1 Only)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 14 | 0 | 0 | 1 |
| **`WARNING`** | 7 | 5 | 3 | 0 |
| **`THREAT`** | 0 | 0 | 10 | 0 |
| **`DANGER`** | 1 | 1 | 0 | 8 |

### 4x4 Confusion Matrix — Run B (Stage 1 + Stage 2 Gemini)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 15 | 0 | 0 | 0 |
| **`WARNING`** | 7 | 5 | 3 | 0 |
| **`THREAT`** | 0 | 0 | 10 | 0 |
| **`DANGER`** | 1 | 0 | 0 | 9 |

## Banter Subset (`is_banter == True`)

Sample count: **7** clips (`NORMAL=7`, `WARNING=0`, `THREAT=0`, `DANGER=0`, `is_banter=7`, `has_custom_slang=0`).

| Metric | Run A: Stage 1 Only | Run B: Stage 1 + Stage 2 (Gemini) | Delta |
| :--- | :---: | :---: | :---: |
| Overall 4-Class Accuracy | 85.71% | 100.00% | +14.29 pp |
| Macro Precision | 0.2500 | 0.2500 | +0.0000 |
| Macro Recall | 0.2143 | 0.2500 | +0.0357 |
| Macro F1 | 0.2308 | 0.2500 | +0.0192 |
| Weighted F1 | 0.9231 | 1.0000 | +0.0769 |
| Binary Harmful Accuracy (THREAT+DANGER) | 85.71% | 100.00% | +14.29 pp |
| Binary Harmful Precision | 0.0000 | 0.0000 | +0.0000 |
| Binary Harmful Recall | 0.0000 | 0.0000 | +0.0000 |
| Binary Harmful F1 | 0.0000 | 0.0000 | +0.0000 |
| NORMAL False Positive Rate | 14.29% | 0.00% | -14.29 pp |
| Playful-Banter False Positive Rate | 14.29% | 0.00% | -14.29 pp |
| DANGER False Negative Rate | N/A | N/A | — |
| ASR Acceptance Rate (`TRANSCRIBED`) | 100.00% | 100.00% | +0.00 pp |
| Mean WER (All Clips) | 29.28% | 26.43% | -2.85 pp |
| Median WER (All Clips) | 30.00% | 25.00% | -5.00 pp |
| Mean WER (Accepted `TRANSCRIBED`) | 29.28% | 26.43% | -2.85 pp |
| Median WER (Accepted `TRANSCRIBED`) | 30.00% | 25.00% | -5.00 pp |
| Median End-to-End Latency | 2090.6 ms | 2876.1 ms | +785.5 ms |
| p95 End-to-End Latency | 2933.5 ms | 41744.5 ms | +38811.0 ms |
| Stage 2 Trigger Rate | 42.86% (3/7) | 42.86% (3/7) | — |
| Stage 2 `FAILED_FALLBACK` Count | N/A (disabled) | 0 | — |

- **Active Gemini Model Breakdown (Run B):** `gemini-3.5-flash-lite`: 3

### Per-Class Precision, Recall, F1, and Support

| Class | Support | Run A Prec | Run A Rec | Run A F1 | Run B Prec | Run B Rec | Run B F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NORMAL` | 7 | 1.0000 | 0.8571 | 0.9231 | 1.0000 | 1.0000 | 1.0000 |
| `WARNING` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `THREAT` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `DANGER` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |

### 4x4 Confusion Matrix — Run A (Stage 1 Only)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 6 | 0 | 0 | 1 |
| **`WARNING`** | 0 | 0 | 0 | 0 |
| **`THREAT`** | 0 | 0 | 0 | 0 |
| **`DANGER`** | 0 | 0 | 0 | 0 |

### 4x4 Confusion Matrix — Run B (Stage 1 + Stage 2 Gemini)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 7 | 0 | 0 | 0 |
| **`WARNING`** | 0 | 0 | 0 | 0 |
| **`THREAT`** | 0 | 0 | 0 | 0 |
| **`DANGER`** | 0 | 0 | 0 | 0 |

## Custom Slang Subset (`has_custom_slang == True`)

Sample count: **5** clips (`NORMAL=0`, `WARNING=5`, `THREAT=0`, `DANGER=0`, `is_banter=0`, `has_custom_slang=5`).

| Metric | Run A: Stage 1 Only | Run B: Stage 1 + Stage 2 (Gemini) | Delta |
| :--- | :---: | :---: | :---: |
| Overall 4-Class Accuracy | 40.00% | 40.00% | +0.00 pp |
| Macro Precision | 0.2500 | 0.2500 | +0.0000 |
| Macro Recall | 0.1000 | 0.1000 | +0.0000 |
| Macro F1 | 0.1429 | 0.1429 | +0.0000 |
| Weighted F1 | 0.5714 | 0.5714 | +0.0000 |
| Binary Harmful Accuracy (THREAT+DANGER) | 60.00% | 60.00% | +0.00 pp |
| Binary Harmful Precision | 0.0000 | 0.0000 | +0.0000 |
| Binary Harmful Recall | 0.0000 | 0.0000 | +0.0000 |
| Binary Harmful F1 | 0.0000 | 0.0000 | +0.0000 |
| NORMAL False Positive Rate | N/A | N/A | — |
| Playful-Banter False Positive Rate | N/A | N/A | — |
| DANGER False Negative Rate | N/A | N/A | — |
| ASR Acceptance Rate (`TRANSCRIBED`) | 100.00% | 100.00% | +0.00 pp |
| Mean WER (All Clips) | 33.21% | 27.50% | -5.71 pp |
| Median WER (All Clips) | 28.57% | 28.57% | +0.00 pp |
| Mean WER (Accepted `TRANSCRIBED`) | 33.21% | 27.50% | -5.71 pp |
| Median WER (Accepted `TRANSCRIBED`) | 28.57% | 28.57% | +0.00 pp |
| Median End-to-End Latency | 2240.9 ms | 16227.6 ms | +13986.8 ms |
| p95 End-to-End Latency | 2332.0 ms | 242086.9 ms | +239754.9 ms |
| Stage 2 Trigger Rate | 100.00% (5/5) | 100.00% (5/5) | — |
| Stage 2 `FAILED_FALLBACK` Count | N/A (disabled) | 1 | — |

- **Active Gemini Model Breakdown (Run B):** `gemini-3.1-flash-lite`: 3, `gemini-3.5-flash-lite`: 1

### Per-Class Precision, Recall, F1, and Support

| Class | Support | Run A Prec | Run A Rec | Run A F1 | Run B Prec | Run B Rec | Run B F1 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `NORMAL` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `WARNING` | 5 | 1.0000 | 0.4000 | 0.5714 | 1.0000 | 0.4000 | 0.5714 |
| `THREAT` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |
| `DANGER` | 0 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 |

### 4x4 Confusion Matrix — Run A (Stage 1 Only)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 0 | 0 | 0 | 0 |
| **`WARNING`** | 1 | 2 | 2 | 0 |
| **`THREAT`** | 0 | 0 | 0 | 0 |
| **`DANGER`** | 0 | 0 | 0 | 0 |

### 4x4 Confusion Matrix — Run B (Stage 1 + Stage 2 Gemini)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
| :--- | :---: | :---: | :---: | :---: |
| **`NORMAL`** | 0 | 0 | 0 | 0 |
| **`WARNING`** | 1 | 2 | 2 | 0 |
| **`THREAT`** | 0 | 0 | 0 | 0 |
| **`DANGER`** | 0 | 0 | 0 | 0 |
