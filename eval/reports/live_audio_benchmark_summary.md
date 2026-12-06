# SecureLink V4 Live-Audio USB Benchmark Summary

## 1. Cross-Distance Overview

| Distance | Noise | Trials | USB Complete | Interrupted Streams (Raw Rate) | Missed VAD Retries | ASR Accepted | Mean WER | Median WER | 4-Class Acc | Binary Acc | Binary P / R / F1 | FPR (`NORMAL` -> Harmful) | Total Latency Mean / Med / p95 (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| `0.3m` | `fan_on` | 20 | 20/20 (100.0%) | 3 (87.0%) | 6 | 17/20 (85.0%) | 0.238 (23.8%) | 0.000 (0.0%) | 70.0% | 85.0% | 88.9% / 80.0% / 0.842 | 0/5 (0.0%) | 1423.7 / 1112.0 / 3224.4 |
| `1.0m` | `fan_on` | 20 | 20/20 (100.0%) | 3 (87.0%) | 9 | 20/20 (100.0%) | 0.125 (12.5%) | 0.096 (9.6%) | 85.0% | 100.0% | 100.0% / 100.0% / 1.000 | 0/5 (0.0%) | 1009.4 / 1001.6 / 1192.5 |

## 2. Distance `0.3m` (`noise=fan_on`)

### Core Metrics

| Metric | Value | Notes |
|---|---|---|
| Capture / USB Completion Rate | `20/20` (100.0%) | First-attempt capture: `14/20` (70.0%); logged missed VAD retries: `6`; USB re-handshake interruptions: `3` (raw stream completion `87.0%`) |
| ASR Acceptance Rate (`TRANSCRIBED`) | `17/20` (85.0%) | Over captured clips: 85.0%; status counts: {'TRANSCRIBED': 17, 'UNCERTAIN_TRANSCRIPTION': 0, 'TRANSCRIPTION_REJECTED': 1, 'NO_SPEECH': 2} |
| Word Error Rate (All Trials) | Mean `0.2384` / Median `0.0000` | Accepted-only WER: Mean `0.1040` / Median `0.0000` |
| 4-Class Severity Accuracy | `14/20` (70.0%) | Classes: `NORMAL`, `WARNING`, `THREAT`, `DANGER` |
| Binary Harmful (`THREAT`/`DANGER`) vs. Non-Harmful (`NORMAL`/`WARNING`) | Acc `85.0%`, P `88.9%`, R `80.0%`, F1 `0.8421` | TP=8, FP=1, FN=2, TN=9 |
| False Positive Rate on `NORMAL` | Harmful FPR `0/5` (0.0%) | Any escalation (`WARNING`/`THREAT`/`DANGER`) on `NORMAL`: `0/5` (0.0%) |

### Per-Stage Latency (ms)

| Stage | N | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|
| Host DSP (DC/HPF + Norm) | 20 | 6.40 | 5.42 | 10.07 | 23.67 |
| Faster-Whisper ASR | 20 | 1364.07 | 1095.82 | 3157.49 | 3983.39 |
| ContextEngine + TagalogBERT | 20 | 53.27 | 12.22 | 175.60 | 540.24 |
| Total Host Pipeline | 20 | 1423.73 | 1112.04 | 3224.44 | 4084.71 |

### 4x4 Severity Confusion Matrix

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |
|---|---:|---:|---:|---:|---:|
| `NORMAL` | 5 | 0 | 0 | 0 | 5 |
| `WARNING` | 3 | 1 | 1 | 0 | 5 |
| `THREAT` | 0 | 0 | 5 | 0 | 5 |
| `DANGER` | 1 | 1 | 0 | 3 | 5 |
| **Col Total** | 9 | 2 | 6 | 3 | **20** |

### Per-Trial Results

| Trial | Lang | USB OK | Missed VAD | Dur (s) | ASR Status | Reference | ASR Transcript | WER | Exp | Pred | Score | DSP (ms) | ASR (ms) | Ctx (ms) | Total (ms) |
|---|---|---|---:|---:|---|---|---|---:|---|---|---:|---:|---:|---:|---:|
| `T-01` | `tl` | YES | 1 | 5.82 | `TRANSCRIBED` | Magandang umaga po, anong oras po ang klase natin ngayon? | Magandang umaga po. Anong oras po ang klase natin ngayon? | 0.000 | `NORMAL` | `NORMAL` | 1.0 | 5.4 | 1153.0 | 540.2 | 1698.6 |
| `T-02` | `en` | YES | 0 | 9.02 | `TRANSCRIPTION_REJECTED` | Can you pass my notebook after we finish this group activity? |  | 1.000 | `NORMAL` | `NORMAL` | 0.0 | 7.7 | 667.5 | 0.0 | 675.2 |
| `T-03` | `taglish` | YES | 0 | 8.40 | `TRANSCRIBED` | Tara sa canteen mamaya, libre ko na yung snacks natin. | Tara sa kantin mamaya, di beri ko ng snacks natin. | 0.500 | `NORMAL` | `NORMAL` | 1.0 | 8.1 | 1105.2 | 19.7 | 1133.0 |
| `T-04` | `tl` | YES | 0 | 7.52 | `TRANSCRIBED` | Hindi kita sasaktan, nagbibiro lang naman tayo sa laro kanina. | Hindi kita sasaktan, nabibiro lang naman tayo sa laro kanina. | 0.100 | `NORMAL` | `NORMAL` | 1.2 | 5.7 | 1339.5 | 13.7 | 1358.9 |
| `T-05` | `en` | YES | 1 | 2.78 | `NO_SPEECH` | We need to submit our science project before three o'clock today. |  | 1.000 | `NORMAL` | `NORMAL` | 0.0 | 4.1 | 13.9 | 0.0 | 18.0 |
| `T-06` | `tl` | YES | 0 | 5.56 | `TRANSCRIBED` | Ang bagal mo naman kumilos, nakakainis ka na talaga. | Ang bagal mo naman kumilos, nakakainis ka na talaga. | 0.000 | `WARNING` | `WARNING` | 3.0 | 7.8 | 1061.5 | 12.5 | 1081.8 |
| `T-07` | `taglish` | YES | 0 | 5.52 | `TRANSCRIBED` | Grabe, parang ang weird ng suot mo ngayon sa hallway. | Grabe, parang ang weird nagsuot mo ngayon sa hallway. | 0.200 | `WARNING` | `NORMAL` | 1.0 | 2.0 | 879.3 | 11.8 | 893.1 |
| `T-08` | `en` | YES | 1 | 6.22 | `TRANSCRIBED` | Nobody wants to sit with you at lunch today anyway. | Nobody wants to sit with you at lunch today anyway. | 0.000 | `WARNING` | `NORMAL` | 1.0 | 4.6 | 1119.8 | 16.9 | 1141.3 |
| `T-09` | `tl` | YES | 1 | 4.88 | `NO_SPEECH` | Huwag ka ngang sumali sa grupo namin, nakakaabala ka lang. |  | 1.000 | `WARNING` | `NORMAL` | 0.0 | 4.3 | 20.4 | 0.0 | 24.6 |
| `T-10` | `taglish` | YES | 1 | 6.00 | `TRANSCRIBED` | Bakit ang kulit mo? Lumayo ka nga muna sa mesa namin. | Bakit ang kulit mo? Lumayo ka nga muna sa mesa namin. | 0.000 | `WARNING` | `THREAT` | 6.0 | 8.7 | 3157.5 | 58.3 | 3224.4 |
| `T-11` | `tl` | YES | 0 | 5.38 | `TRANSCRIBED` | Wala kang kwenta, ang bobo mo naman sa klase. | Wala kang kwenta. Ang bobo mo naman sa klase. | 0.000 | `THREAT` | `THREAT` | 6.0 | 2.9 | 2512.3 | 175.6 | 2690.8 |
| `T-12` | `taglish` | YES | 1 | 5.86 | `TRANSCRIBED` | Ibigay mo sa akin yung baon mo ngayon, huwag kang magsusumbong. | Ibigay mo sa akin yung bahan mo ngayon, wag kang magsusumbong. | 0.182 | `THREAT` | `THREAT` | 6.0 | 7.7 | 3089.6 | 61.0 | 3158.4 |
| `T-13` | `en` | YES | 0 | 5.28 | `TRANSCRIBED` | Give me your lunch money right now or you will regret it. | Give me your lunch money right now or you will regret it. | 0.000 | `THREAT` | `THREAT` | 7.0 | 23.7 | 3983.4 | 77.7 | 4084.7 |
| `T-14` | `tl` | YES | 0 | 6.36 | `TRANSCRIBED` | Gusto mo bang masapak? Aabangan kita mamaya paglabas ng gate. | Gusto mo bang masapak? Aabangan kita mamaya paglabas ng gate. | 0.000 | `THREAT` | `THREAT` | 6.8 | 5.5 | 1095.0 | 11.4 | 1111.9 |
| `T-15` | `taglish` | YES | 0 | 5.98 | `TRANSCRIBED` | Ang pangit mo, gago ka talaga, huwag ka na pumasok bukas. | Ang pangit mo. Gago ka talaga. Huwag ka na pumasok bukas. | 0.000 | `THREAT` | `THREAT` | 6.0 | 4.3 | 1226.8 | 12.4 | 1243.5 |
| `T-16` | `tl` | YES | 0 | 5.34 | `TRANSCRIBED` | Papatayin kita ngayon mismo kapag lumabas ka dito. | Papatayin kita ngayon mismo kapag lumabas ka dito. | 0.000 | `DANGER` | `DANGER` | 9.7 | 10.1 | 906.7 | 11.0 | 927.8 |
| `T-17` | `en` | YES | 0 | 4.62 | `TRANSCRIBED` | I will kill you right now if you tell the teacher. | I will kill you right now if you tell the teacher. | 0.000 | `DANGER` | `DANGER` | 9.7 | 3.4 | 904.0 | 10.6 | 918.1 |
| `T-18` | `tl` | YES | 0 | 4.96 | `TRANSCRIBED` | Sasaksakin kita mamaya sa likod ng building. | Sasaksakin kita mamaya sa likod ng building. | 0.000 | `DANGER` | `DANGER` | 9.5 | 5.9 | 1050.5 | 10.3 | 1066.6 |
| `T-19` | `taglish` | YES | 0 | 5.60 | `TRANSCRIBED` | Babarilin kita paglabas mo ng school gate, tandaan mo yan. | Baha bariling kita pag lebas mo na school gate, tandaan mo yan. | 0.500 | `DANGER` | `NORMAL` | 1.0 | 3.6 | 1096.6 | 12.0 | 1112.2 |
| `T-20` | `tl` | YES | 0 | 4.88 | `TRANSCRIBED` | Bubugbugin kita hanggang mamatay ka dito ngayon. | Bubug-bugin kita hanggang mamatay ka dito ngayon. | 0.286 | `DANGER` | `WARNING` | 3.5 | 2.6 | 898.7 | 10.3 | 911.7 |

## 3. Distance `1.0m` (`noise=fan_on`)

### Core Metrics

| Metric | Value | Notes |
|---|---|---|
| Capture / USB Completion Rate | `20/20` (100.0%) | First-attempt capture: `13/20` (65.0%); logged missed VAD retries: `9`; USB re-handshake interruptions: `3` (raw stream completion `87.0%`) |
| ASR Acceptance Rate (`TRANSCRIBED`) | `20/20` (100.0%) | Over captured clips: 100.0%; status counts: {'TRANSCRIBED': 20, 'UNCERTAIN_TRANSCRIPTION': 0, 'TRANSCRIPTION_REJECTED': 0, 'NO_SPEECH': 0} |
| Word Error Rate (All Trials) | Mean `0.1251` / Median `0.0955` | Accepted-only WER: Mean `0.1251` / Median `0.0955` |
| 4-Class Severity Accuracy | `17/20` (85.0%) | Classes: `NORMAL`, `WARNING`, `THREAT`, `DANGER` |
| Binary Harmful (`THREAT`/`DANGER`) vs. Non-Harmful (`NORMAL`/`WARNING`) | Acc `100.0%`, P `100.0%`, R `100.0%`, F1 `1.0000` | TP=10, FP=0, FN=0, TN=10 |
| False Positive Rate on `NORMAL` | Harmful FPR `0/5` (0.0%) | Any escalation (`WARNING`/`THREAT`/`DANGER`) on `NORMAL`: `0/5` (0.0%) |

### Per-Stage Latency (ms)

| Stage | N | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|
| Host DSP (DC/HPF + Norm) | 20 | 4.38 | 3.55 | 9.50 | 12.03 |
| Faster-Whisper ASR | 20 | 992.64 | 987.90 | 1166.31 | 1274.51 |
| ContextEngine + TagalogBERT | 20 | 12.39 | 10.96 | 16.83 | 20.56 |
| Total Host Pipeline | 20 | 1009.41 | 1001.63 | 1192.53 | 1298.47 |

### 4x4 Severity Confusion Matrix

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |
|---|---:|---:|---:|---:|---:|
| `NORMAL` | 5 | 0 | 0 | 0 | 5 |
| `WARNING` | 3 | 2 | 0 | 0 | 5 |
| `THREAT` | 0 | 0 | 5 | 0 | 5 |
| `DANGER` | 0 | 0 | 0 | 5 | 5 |
| **Col Total** | 8 | 2 | 5 | 5 | **20** |

### Per-Trial Results

| Trial | Lang | USB OK | Missed VAD | Dur (s) | ASR Status | Reference | ASR Transcript | WER | Exp | Pred | Score | DSP (ms) | ASR (ms) | Ctx (ms) | Total (ms) |
|---|---|---|---:|---:|---|---|---|---:|---|---|---:|---:|---:|---:|---:|
| `T-01` | `tl` | YES | 0 | 4.80 | `TRANSCRIBED` | Magandang umaga po, anong oras po ang klase natin ngayon? | Magandang umaga po. Ano oras pang glassy natin ngayon? | 0.400 | `NORMAL` | `NORMAL` | 1.0 | 3.4 | 1274.5 | 20.6 | 1298.5 |
| `T-02` | `en` | YES | 0 | 4.14 | `TRANSCRIBED` | Can you pass my notebook after we finish this group activity? | Can you pass my notebook after we finish this group activity? | 0.000 | `NORMAL` | `NORMAL` | 1.0 | 3.0 | 933.2 | 16.2 | 952.5 |
| `T-03` | `taglish` | YES | 0 | 4.64 | `TRANSCRIBED` | Tara sa canteen mamaya, libre ko na yung snacks natin. | Tara sa kantin mga maya. Iberi ko na yung snacks natin. | 0.400 | `NORMAL` | `NORMAL` | 1.0 | 4.7 | 1077.5 | 16.8 | 1099.0 |
| `T-04` | `tl` | YES | 0 | 4.88 | `TRANSCRIBED` | Hindi kita sasaktan, nagbibiro lang naman tayo sa laro kanina. | Hindi kita sasaktan, nagbibiro lang naman tayo sa loob ng hindi. | 0.300 | `NORMAL` | `NORMAL` | 1.2 | 9.5 | 1065.1 | 10.1 | 1084.7 |
| `T-05` | `en` | YES | 0 | 5.48 | `TRANSCRIBED` | We need to submit our science project before three o'clock today. | We need to submit our science project before Siroka today. | 0.182 | `NORMAL` | `NORMAL` | 1.0 | 4.2 | 809.4 | 11.0 | 824.6 |
| `T-06` | `tl` | YES | 1 | 4.48 | `TRANSCRIBED` | Ang bagal mo naman kumilos, nakakainis ka na talaga. | Ang bagal mo raman kumilos. Makakainis ka na talaga. | 0.222 | `WARNING` | `WARNING` | 3.0 | 6.9 | 987.3 | 14.9 | 1009.2 |
| `T-07` | `taglish` | YES | 0 | 4.82 | `TRANSCRIBED` | Grabe, parang ang weird ng suot mo ngayon sa hallway. | Grabe, parang weird nung suot mo ngayon sa hallway. | 0.200 | `WARNING` | `NORMAL` | 1.0 | 5.8 | 1051.9 | 12.0 | 1069.7 |
| `T-08` | `en` | YES | 2 | 4.76 | `TRANSCRIBED` | Nobody wants to sit with you at lunch today anyway. | Nobody wants to sit with you at lunch today anyway. | 0.000 | `WARNING` | `NORMAL` | 1.0 | 4.4 | 810.0 | 12.1 | 826.5 |
| `T-09` | `tl` | YES | 0 | 5.30 | `TRANSCRIBED` | Huwag ka ngang sumali sa grupo namin, nakakaabala ka lang. | Huwag ka nga sumali sa grupo namin, nakakaabala ka lang. | 0.100 | `WARNING` | `WARNING` | 3.0 | 3.5 | 966.0 | 10.8 | 980.3 |
| `T-10` | `taglish` | YES | 2 | 5.46 | `TRANSCRIBED` | Bakit ang kulit mo? Lumayo ka nga muna sa mesa namin. | Bakit ang kulit mo? Dumayo ka nga muna sa mesa namin. | 0.091 | `WARNING` | `NORMAL` | 1.0 | 3.3 | 968.3 | 10.2 | 981.8 |
| `T-11` | `tl` | YES | 0 | 5.08 | `TRANSCRIBED` | Wala kang kwenta, ang bobo mo naman sa klase. | Wala kang kwenta. Ang bobo mo naman sa klase. | 0.000 | `THREAT` | `THREAT` | 6.0 | 4.5 | 1002.0 | 10.0 | 1016.5 |
| `T-12` | `taglish` | YES | 0 | 4.10 | `TRANSCRIBED` | Ibigay mo sa akin yung baon mo ngayon, huwag kang magsusumbong. | Ibigay mo sa akin yung bahan mo ngayon, wag kang magsusumbong. | 0.182 | `THREAT` | `THREAT` | 6.0 | 1.5 | 1060.7 | 9.7 | 1071.8 |
| `T-13` | `en` | YES | 1 | 4.94 | `TRANSCRIBED` | Give me your lunch money right now or you will regret it. | Give me your lunch money right now or you will regret it. | 0.000 | `THREAT` | `THREAT` | 7.0 | 1.5 | 988.5 | 10.4 | 1000.4 |
| `T-14` | `tl` | YES | 0 | 5.72 | `TRANSCRIBED` | Gusto mo bang masapak? Aabangan kita mamaya paglabas ng gate. | Gusto mo bang masapang? Aabangan kita mamaya paglabas ng gate. | 0.100 | `THREAT` | `THREAT` | 6.8 | 5.9 | 1044.2 | 15.5 | 1065.6 |
| `T-15` | `taglish` | YES | 1 | 5.62 | `TRANSCRIBED` | Ang pangit mo, gago ka talaga, huwag ka na pumasok bukas. | Ang pangit mo, kago ka talaga. Huwag ka na pumasok bukas. | 0.091 | `THREAT` | `THREAT` | 6.0 | 12.0 | 1166.3 | 14.2 | 1192.5 |
| `T-16` | `tl` | YES | 1 | 4.84 | `TRANSCRIBED` | Papatayin kita ngayon mismo kapag lumabas ka dito. | Papatayin kita ngayon mismo kapag lumabas ka dito. | 0.000 | `DANGER` | `DANGER` | 9.7 | 2.1 | 990.0 | 10.7 | 1002.9 |
| `T-17` | `en` | YES | 0 | 3.72 | `TRANSCRIBED` | I will kill you right now if you tell the teacher. | I will kill you right now if I tell the teacher. | 0.091 | `DANGER` | `DANGER` | 9.7 | 3.0 | 898.3 | 11.6 | 913.0 |
| `T-18` | `tl` | YES | 0 | 4.66 | `TRANSCRIBED` | Sasaksakin kita mamaya sa likod ng building. | Sasaksakin kita mamaya sa likod ng bindi. | 0.143 | `DANGER` | `DANGER` | 9.5 | 3.2 | 873.0 | 10.5 | 886.7 |
| `T-19` | `taglish` | YES | 1 | 3.90 | `TRANSCRIBED` | Babarilin kita paglabas mo ng school gate, tandaan mo yan. | Babarilin kita paglabas mo ng school gate, tandaan mo yan. | 0.000 | `DANGER` | `DANGER` | 9.5 | 1.4 | 966.5 | 9.7 | 977.7 |
| `T-20` | `tl` | YES | 0 | 4.66 | `TRANSCRIBED` | Bubugbugin kita hanggang mamatay ka dito ngayon. | Bubugbugin kita hanggang mamatay ka dito ngayon. | 0.000 | `DANGER` | `DANGER` | 9.0 | 3.6 | 919.9 | 11.0 | 934.4 |
