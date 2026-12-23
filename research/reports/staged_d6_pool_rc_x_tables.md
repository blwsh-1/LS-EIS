# Stage D6 池设计评估表（RC / 弧内扩散 X）

## 0. 基线核对（AUTO p9_v1，23 条真实谱）

| 谱 | chosen | state | Rwp_w% | BIC | 模型数 | 耗时s | 与D5一致 |
|---|---|---|---|---|---|---|---|
| 2EMC1-1_100mA | V-K1-ZARC-L | A | 6.581 | -663.52 | 26 | 62.7 | True |
| 2EMC1-1_150mA | V-K1-ZARC-L | A | 7.504 | -634.13 | 26 | 50.7 | True |
| 2EMC1-1_200mA | V-K1-ZARC-L | C | 8.543 | -605.10 | 26 | 36.2 | True |
| 2EMC1-1_350mA | V-K1-ZARC-L | A | 8.413 | -608.52 | 26 | 52.8 | True |
| 2EMC1-1_500mA | V-K1-ZARC-L | A | 10.639 | -555.95 | 26 | 61.2 | True |
| 2EMC1-1_50mA | V-K1-ZARC-L | C | 7.505 | -634.10 | 26 | 84.6 | True |
| 2EMC1-1_5mA | P-RW | C | 30.113 | -337.04 | 24 | 43.8 | True |
| 2EMC1-1_670mA | V-K1-ZARC-L | A | 13.104 | -509.26 | 26 | 46.2 | True |
| 2EMC1-1_750mA | V-K1-ZARC-L | A | 17.491 | -444.58 | 26 | 30.0 | True |
| MoO3-OER-0.7V | V-K1-ZARC-W | C | 2.974 | -918.28 | 21 | 73.6 | True |
| MoO3-OER-0.8V | P-arcRL-mix | A | 1.018 | -1160.63 | 21 | 97.5 | True |
| MoO3-OER-0.9V | P-2arc-LR | C | 1.201 | -1120.36 | 23 | 100.7 | True |
| MoO3-OER-1.0V | P-arcLpar | C | 2.734 | -934.04 | 23 | 70.1 | True |
| MoO3-OER-1.1V | V-K1-ZARC-W | C | 1.623 | -1066.06 | 23 | 93.2 | True |
| MoO3-OER-1.2V | V-K2-ZARC | B | 1.332 | -1104.72 | 23 | 80.7 | True |
| MoO3-OER-1.3V | N-nested1-Ws | A | 2.192 | -987.89 | 23 | 64.6 | True |
| MoO3-环氧化-0.7V | P-par2-W | C | 4.105 | -825.23 | 21 | 83.8 | True |
| MoO3-环氧化-0.8V | V-K1-ZARC-W | C | 2.120 | -1000.90 | 23 | 101.5 | True |
| MoO3-环氧化-0.9V | V-K2-ZARC | B | 2.279 | -973.64 | 23 | 64.6 | True |
| MoO3-环氧化-1.1V | V-K1-ZARC-W | C | 1.974 | -1018.33 | 23 | 73.2 | True |
| MoO3-环氧化-1.2V | P-3branch | B | 1.227 | -1115.14 | 23 | 55.6 | True |
| MoO3-环氧化-1.3V | V-K1-ZARC-W | B | 1.780 | -1043.53 | 23 | 58.3 | True |
| MoO3-环氧化-1V | P-arcLpar | C | 3.348 | -884.59 | 23 | 86.3 | True |

## 1. RC（V-K1-RC / V-K2-RC）

| 谱 | V18 chosen/state/Rwp | V16 chosen/state/Rwp | RC最优(模型/Rwp/ΔBIC/名次) | n_max(ZARC) | t18/t16 s |
|---|---|---|---|---|---|
| 2EMC1-1_100mA | V-K1-ZARC-L/C/6.58 | V-K1-ZARC-L/C/6.58 | V-K1-RC/45.76/+424.9/17 | 1.0000 | 22.7/16.2 |
| 2EMC1-1_150mA | V-K1-ZARC-L/A/7.50 | V-K1-ZARC-L/A/7.50 | V-K1-RC/41.77/+375.1/16 | 1.0000 | 17.0/12.7 |
| 2EMC1-1_200mA | V-K1-ZARC-L/C/8.54 | V-K1-ZARC-L/C/8.54 | V-K1-RC/39.16/+331.6/16 | 1.0000 | 12.5/10.5 |
| 2EMC1-1_350mA | V-K1-ZARC-L/A/8.41 | V-K1-ZARC-L/A/8.41 | V-K1-RC/34.50/+306.6/14 | 1.0000 | 11.5/8.9 |
| 2EMC1-1_500mA | V-K1-ZARC-L/A/10.64 | V-K1-ZARC-L/A/10.64 | V-K1-RC/33.24/+245.8/10 | 1.0000 | 7.2/5.3 |
| 2EMC1-1_50mA | V-K1-ZARC-L/C/7.51 | V-K1-ZARC-L/C/7.51 | V-K1-RC/49.87/+414.8/15 | 1.0000 | 14.4/13.3 |
| 2EMC1-1_5mA | None/C/nan | None/C/nan | V-K1-RC/53.94/+385.6/12 | 1.0000 | 25.6/20.2 |
| 2EMC1-1_670mA | V-K1-ZARC-L/A/13.10 | V-K1-ZARC-L/A/13.10 | V-K1-RC/32.88/+196.6/7 | 1.0000 | 10.9/8.4 |
| 2EMC1-1_750mA | V-K1-ZARC-L/A/17.49 | V-K1-ZARC-L/A/17.49 | V-K1-RC/33.44/+135.8/4 | 1.0000 | 34.3/28.9 |
| MoO3-OER-0.7V | V-K2-ZARC-W/A/2.02 | V-K2-ZARC-W/A/2.02 | V-K1-RC/31.78/+682.6/10 | 0.9601 | 6.0/5.6 |
| MoO3-OER-0.8V | V-K1-ZARC-W/C/2.66 | V-K1-ZARC-W/C/2.66 | V-K1-RC/30.15/+714.6/12 | 0.9569 | 12.2/11.8 |
| MoO3-OER-0.9V | V-K1-ZARC-Ws/C/2.22 | V-K1-ZARC-Ws/C/2.22 | V-K1-RC/20.50/+701.5/11 | 0.8966 | 15.8/12.7 |
| MoO3-OER-1.0V | V-K1-ZARC-W/C/3.20 | V-K1-ZARC-W/C/3.20 | V-K1-RC/7.96/+337.9/12 | 0.9575 | 14.7/14.9 |
| MoO3-OER-1.1V | V-K1-ZARC-W/C/1.62 | V-K1-ZARC-W/C/1.62 | V-K1-RC/6.52/+569.5/10 | 0.7753 | 7.2/5.6 |
| MoO3-OER-1.2V | V-K2-ZARC/A/1.33 | V-K2-ZARC/A/1.33 | V-K1-RC/8.45/+506.5/13 | 0.8231 | 26.4/25.3 |
| MoO3-OER-1.3V | V-K1-ZARC-W/A/2.31 | V-K1-ZARC-W/A/2.31 | V-K1-RC/14.90/+453.5/12 | 1.0000 | 26.9/29.8 |
| MoO3-环氧化-0.7V | V-K1-RC/C/34.39 | None/C/nan | V-K1-RC/34.39/+629.5/12 | 1.0000 | 14.3/13.9 |
| MoO3-环氧化-0.8V | V-K1-ZARC-Ws/A/1.71 | V-K1-ZARC-Ws/A/1.71 | V-K1-RC/26.86/+718.6/11 | 1.0000 | 14.5/13.8 |
| MoO3-环氧化-0.9V | V-K2-ZARC/B/2.28 | V-K2-ZARC/B/2.28 | V-K1-RC/18.52/+492.1/12 | 1.0000 | 10.6/9.3 |
| MoO3-环氧化-1.1V | V-K1-ZARC-W/C/1.97 | V-K1-ZARC-W/C/1.97 | V-K1-RC/6.80/+485.1/10 | 0.9030 | 8.6/9.5 |
| MoO3-环氧化-1.2V | V-K2-ZARC/A/1.33 | V-K2-ZARC/A/1.33 | V-K1-RC/8.12/+508.1/12 | 0.7871 | 8.6/9.9 |
| MoO3-环氧化-1.3V | V-K1-ZARC-W/A/1.78 | V-K1-ZARC-W/A/1.78 | V-K1-RC/12.79/+477.3/13 | 1.0000 | 22.6/22.2 |
| MoO3-环氧化-1V | V-K1-ZARC-Ws/A/3.21 | V-K1-ZARC-Ws/A/3.21 | V-K1-RC/10.86/+340.2/11 | 1.0000 | 7.6/9.3 |

## 2. 弧内扩散 X 族（36 模型）

| 谱 | 基线chosen/state/Rwp | 最优X(模型/ΔBIC/Rwp/severe) | 可采纳X最优(模型/ΔBIC/Rwp/严重) | 合并shadow | 合并最优可采纳 | tX/tAUTO s |
|---|---|---|---|---|---|---|
| 2EMC1-1_100mA | V-K1-ZARC-L/A/6.58 | X-PALL-K1-ZARC-W/+323.1/27.84/True | X-PALL-K1-ZARC-W/+323.1/27.84/True | V-K1-ZARC-L | V-K1-ZARC-L | 45.1/62.7 |
| 2EMC1-1_150mA | V-K1-ZARC-L/A/7.50 | X-PALL-K1-ZARC-W/+290.7/27.48/True | X-PALL-K1-ZARC-W/+290.7/27.48/True | V-K1-ZARC-L | V-K1-ZARC-L | 27.3/50.7 |
| 2EMC1-1_200mA | V-K1-ZARC-L/C/8.54 | X-PALL-K1-ZARC-W/+264.3/27.80/True | X-PALL-K1-ZARC-W/+264.3/27.80/True | V-K1-ZARC-L | V-K1-ZARC-L | 23.1/36.2 |
| 2EMC1-1_350mA | V-K1-ZARC-L/A/8.41 | X-PALL-K1-ZARC-W/+266.4/27.64/True | X-PALL-K1-ZARC-W/+266.4/27.64/True | V-K1-ZARC-L | V-K1-ZARC-L | 21.1/52.8 |
| 2EMC1-1_500mA | V-K1-ZARC-L/A/10.64 | X-RSER-K1-ZARC-W/+226.5/29.25/True | X-RSER-K1-ZARC-W/+226.5/29.25/True | V-K1-ZARC-L | V-K1-ZARC-L | 21.2/61.2 |
| 2EMC1-1_50mA | V-K1-ZARC-L/C/7.51 | X-PALL-K1-ZARC-W/+292.4/27.69/True | X-PALL-K1-ZARC-W/+292.4/27.69/True | V-K1-ZARC-L | V-K1-ZARC-L | 44.3/84.6 |
| 2EMC1-1_5mA | P-RW/C/30.11 | X-RSER-K1-ZARC-W/+5.5/28.97/True | - | P-RW | P-RW | 59.1/43.8 |
| 2EMC1-1_670mA | V-K1-ZARC-L/A/13.10 | X-RSER-K1-ZARC-W/+189.5/30.54/True | X-RSER-K1-ZARC-W/+189.5/30.54/True | V-K1-ZARC-L | V-K1-ZARC-L | 21.6/46.2 |
| 2EMC1-1_750mA | V-K1-ZARC-L/A/17.49 | X-PALL-K1-ZARC-W/+139.2/32.56/True | X-RSER-K1-ZARC-W/+143.9/33.26/True | V-K1-ZARC-L | V-K1-ZARC-L | 36.0/30.0 |
| MoO3-OER-0.7V | V-K1-ZARC-W/C/2.97 | X-QSER-K3-ZARC-W/-115.2/1.65/True | X-QSER-K2-ZARC-W/-80.4/2.02/False | X-QSER-K2-ZARC-W* | X-QSER-K2-ZARC-W | 77.7/73.6 |
| MoO3-OER-0.8V | P-arcRL-mix/A/1.02 | X-PALL-K2-ZARC-W/+68.2/1.37/True | X-PALL-K1-ZARC-Wo/+141.2/1.93/True | P-arcRL-mix | P-arcRL-mix | 74.2/97.5 |
| MoO3-OER-0.9V | P-2arc-LR/C/1.20 | X-RSER-K2-ZARC-Ws/-55.1/0.96/True | X-QSER-K2-ZARC-W/+64.3/1.59/True | P-2arc-LR | P-2arc-LR | 73.3/100.7 |
| MoO3-OER-1.0V | P-arcLpar/C/2.73 | X-RSER-K3-ZARC-W/-99.0/1.65/True | X-QSER-K1-ZARC-W/+6.4/2.86/False | P-arcLpar | P-arcLpar | 102.8/70.1 |
| MoO3-OER-1.1V | V-K1-ZARC-W/C/1.62 | X-QSER-K3-ZARC-Ws/-290.1/0.43/True | X-RSER-K1-ZARC-W/+0.7/1.63/False | V-K1-ZARC-W | V-K1-ZARC-W | 57.8/93.2 |
| MoO3-OER-1.2V | V-K2-ZARC/B/1.33 | X-RSER-K3-ZARC-Ws/-94.8/0.82/True | X-QSER-K2-ZARC-Ws/-14.2/1.21/False | X-QSER-K2-ZARC-Ws* | X-QSER-K2-ZARC-Ws | 67.3/80.7 |
| MoO3-OER-1.3V | N-nested1-Ws/A/2.19 | X-RSER-K1-ZARC-Ws/+0.0/2.19/False | X-RSER-K1-ZARC-W/+8.1/2.31/False | N-nested1-Ws | N-nested1-Ws | 94.3/64.6 |
| MoO3-环氧化-0.7V | P-par2-W/C/4.10 | X-RSER-K2-ZARC-Ws/-137.0/2.30/True | X-QSER-K1-ZARC-W/+2.1/4.39/False | X-QSER-K1-ZARC-W* | P-par2-W | 86.3/83.8 |
| MoO3-环氧化-0.8V | V-K1-ZARC-W/C/2.12 | X-RSER-K2-ZARC-Ws/-119.7/1.20/True | X-QSER-K1-ZARC-Wo/-22.7/1.89/True | X-QSER-K1-ZARC-W* | X-QSER-K1-ZARC-Wo | 73.0/101.5 |
| MoO3-环氧化-0.9V | V-K2-ZARC/B/2.28 | X-RSER-K2-ZARC-W/+4.4/2.27/False | X-RSER-K2-ZARC-W/+4.4/2.27/False | V-K2-ZARC | V-K2-ZARC | 56.6/64.6 |
| MoO3-环氧化-1.1V | V-K1-ZARC-W/C/1.97 | X-QSER-K3-ZARC-Ws/-235.4/0.66/True | X-QSER-K2-ZARC-Ws/-166.5/0.92/True | X-QSER-K2-ZARC-Ws* | X-QSER-K2-ZARC-Ws | 49.2/73.2 |
| MoO3-环氧化-1.2V | P-3branch/B/1.23 | X-RSER-K3-ZARC-Wo/-82.1/0.83/True | X-QSER-K2-ZARC-Ws/-6.7/1.19/False | X-QSER-K2-ZARC-Ws* | X-QSER-K2-ZARC-Ws | 69.9/55.6 |
| MoO3-环氧化-1.3V | V-K1-ZARC-W/B/1.78 | X-RSER-K3-ZARC-Ws/-7.3/1.51/True | X-RSER-K1-ZARC-W/+0.1/1.78/False | V-K1-ZARC-W | N-nested1-Ws | 69.0/58.3 |
| MoO3-环氧化-1V | P-arcLpar/C/3.35 | X-QSER-K3-ZARC-Ws/-85.3/2.10/True | X-RSER-K1-ZARC-Ws/-19.5/3.09/True | X-RSER-K1-ZARC-Ws* | X-RSER-K1-ZARC-Ws | 73.8/86.3 |
