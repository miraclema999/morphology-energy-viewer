# fig5 派生描述统计说明（S5）

本文件说明同目录下 `fig5_decile_profiles.csv` 与 `fig5_scale_slope_summary.csv` 的构造方式、算法定义与限制。

## 1. 数据源

唯一输入为现有逐样本绘图数据（Rural 情景），每城一个文件：

```
D:\SCI20261108\analysis_workspace_updated_radiation\results\figures\descriptive_raw\
  {Beijing|Shanghai|Guangzhou}\Rural\{City}_Rural_parameter_energy_scatter_data_16features.csv
```

| 项目 | 实测 |
|---|---|
| 城市 | Beijing、Shanghai、Guangzhou |
| 每城行数 | 2048（三城一致） |
| 列数 | 18 = 16 个特征列 + Heating + Cooling |
| 缺失值 | 0 |
| 完全重复行 | 0 |

`Heating` / `Cooling` 为目标列（各样本的供暖、供冷 EUI），与绘图所用列完全相同，未做单位换算、未做归一化、未做任何筛选或剔除。

特征列与稿件标签的对应关系（取自 `scripts/2DplotPrint4.py` 的 `DISPLAY_NAMES`，与 `results/acceptance_and_downstream_evidence/vb_common.py` 的分组口径一致）：

| CSV 列名 | 本表标签 |
|---|---|
| Xsite | X_site |
| Ysite | Y_site |
| site_area | SA |
| plot_aspect_ratio | PAR |
| FAR | FAR |
| BD | BD |
| BSR | BSR |
| building_area | BA |
| building_aspect_ratio | BAR |
| X | X |
| Y | Y |
| AH | AH |
| SVR | SVR |
| WWR | WWR |
| rad_per_area_ratio | SRF_win |
| rad_per_area | RI_win |

两张表均保留 `Column` 列记录原始 CSV 列名，避免标签歧义。

## 2. 等样本十分位算法（`fig5_decile_profiles.csv`）

分档单元为「城市 × 特征 × 目标」，共 3 × 16 × 2 = 96 组，每组独立分档。

1. 取该组 2048 个样本的特征值，用稳定升序排序（`numpy.argsort(kind="mergesort")`）；同值样本保持原始行序，保证结果可复现且与机器相关排序无关。
2. 按排序后的**位置**切分，而非按数值区间切分：n = 2048，2048 = 204 × 10 + 8，故第 1–8 档各 205 个样本，第 9–10 档各 204 个样本。实测 `Count` 取值仅 {204, 205}，96 组均为 10 档。
3. Decile = 1 为特征值最小的一档，Decile = 10 为最大的一档。

各列含义：

- `X_min` / `X_max`：该档内特征值的实际最小／最大值，未外推、未平滑。
- `Mean_X`：该档内特征值的算术均值（档质心）。它不参与分档，仅作为斜率计算的横坐标（见第 3 节）。
- `Mean_EUI`：该档内目标值的算术均值。
- 所有浮点均为原始双精度全精度输出，未四舍五入、未截断有效位。

**同值跨档（tie-splitting）**：等样本分档只保证每档样本数相等，不保证每档特征值互不重叠。实测：

| 特征 | 唯一值数（每城） | 相邻档 X 区间重叠情况 |
|---|---|---|
| AH | 36（20–160，步长 4） | 9/9 个档边界全部重叠，相邻档 X 区间完全交叠 |
| FAR、BD | 1936（另有 112 个重复值） | 无相邻档重叠 |
| 其余 13 个特征 | 2048（无重复） | 无相邻档重叠 |

即：AH 的十分位表反映的是「按样本数等分的 10 组」，其 `Mean_X` 在相邻档间间隔很小、`X_min`/`X_max` 区间互相包含，这是 36 个离散取值在 2048 个样本上做等样本分档的必然结果，不是计算错误。解读 AH 时应以 `Mean_X` 与 `Mean_EUI` 的对应关系为准，不应把 `X_min`/`X_max` 当作互斥区间。其余特征因取值连续且无重复，分档边界干净。

本表不做任何显著性检验（未计算 p 值、未做多重比较校正）。

## 3. 斜率算法（`fig5_scale_slope_summary.csv`）

仅对 X_site、Y_site、SA、BA 四个特征计算，每个「城市 × 特征」一行（3 × 4 = 12 行）；Heating 与 Cooling 作为两组列并列存放，故不增加行数。

**横坐标取档质心 `Mean_X`，不取档边界**。理由：档边界由排序位置决定，对同值样本尤其敏感；质心是该档样本的实际平均位置，跨城市可比。

- 低值段斜率：`Slope_low = (Mean_EUI_D3 − Mean_EUI_D1) / (Mean_X_D3 − Mean_X_D1)`，即 D1 与 D3 两个质心点之间的有限差斜率。
- 高值段斜率：`Slope_high = (Mean_EUI_D10 − Mean_EUI_D8) / (Mean_X_D10 − Mean_X_D8)`，即 D8 与 D10 之间的有限差斜率。
- 低/高比值：`Ratio_low_to_high = Slope_low / Slope_high`。两段斜率同号（供热均为负）时比值为正；比值为 1 表示两段每单位特征值的变化幅度相同。
- 第一档降幅占总降幅比例（`Share_first_step_of_total`）：`(Mean_EUI_D2 − Mean_EUI_D1) / (Mean_EUI_D10 − Mean_EUI_D1)`，即「D1→D2 这一步」的变化量占 D1→D10 全程变化量的比例。供热为下降，故此值为正。
- 低值段降幅占总降幅比例（`Share_low_D1_D3_of_total`）：`(Mean_EUI_D3 − Mean_EUI_D1) / (Mean_EUI_D10 − Mean_EUI_D1)`，作为上一条的补充口径，二者定义不同、不可混用。
- 同时输出 `Mean_EUI_D1/D2/D3/D8/D10` 与 `x_span_low`（`Mean_X_D3 − Mean_X_D1`）、`x_span_high`（`Mean_X_D10 − Mean_X_D8`），使任一条斜率都可从本表反算复核。

**比值不是阈值。** `Ratio_low_to_high` 只描述两段平均斜率的相对陡缓，不含拐点、临界值或分段回归的含义；本表未做分段拟合、未做断点搜索、未对任何位置做阈值判定。

## 4. PAR 幅度算法（`fig5_scale_slope_summary.csv`，`Metric_family = PAR_amplitude`）

每个「城市」一行（3 行）。PAR 为 `plot_aspect_ratio`。

- `Spearman_rho`：用该城全部 2048 个样本的 PAR 与目标值计算 Spearman 秩相关（`scipy.stats.spearmanr`），不分组、不加权。
- `Decile_range`（十分位极差）：10 个档 `Mean_EUI` 的最大值减最小值。它衡量「档均值序列」的峰谷差，不是样本级极差，因此不受单样本离群点支配。
- `Decile_range_pct_of_city_mean`：上述极差 ÷ 该城该目标 2048 个样本的算术均值 × 100，即 `City_mean_EUI` 列。
- `Peak_decile`：`Mean_EUI` 最大的档号。
- `D10_minus_D1`：`Mean_EUI_D10 − Mean_EUI_D1`，按特征值升序排列的首末档之差，**不是**幅度（幅度用 `Decile_range`）。

## 5. 生成后核对

| 校验项 | 要求 | 实测 | 结论 |
|---|---|---|---|
| `fig5_decile_profiles.csv` 行数 | 960（16 × 2 × 3 × 10） | 960 | 通过 |
| 每（城,特征,目标）档数 | 10 | 全部 10 | 通过 |
| 每档样本数 | 204 / 205 | 仅 {204, 205} | 通过 |
| `fig5_scale_slope_summary.csv` 行数 | 15（12 + 3） | 15 | 通过 |
| 供热斜率比 | 约 3.4–10.3 | 3.382–10.249 | 通过（该区间为约数，最小值 3.38 四舍五入为 3.4） |
| 供热 PAR 幅度 | 约 11–28% | 11.019%–28.155% | 通过（28.155% 为 28.2%，在该区间约数范围内） |
| 供冷 PAR 幅度 | 约 0.6–1.3% | 0.579%–1.308% | 通过（0.579% 为 0.58%，1.308% 为 1.31%，均在该区间约数范围内） |

按城市明细（供热斜率比）：Beijing 3.382–7.028，Shanghai 4.018–8.279，Guangzhou 9.768–10.249；最低值出现在 Beijing 的 BA，最高值出现在 Guangzhou 的 X_site。

## 6. 限制与不可做的事

1. **这是派生描述统计，不是管线原生表。** 两张表由当前逐样本绘图 CSV 二次汇总得到，不属于建模管线产出的任何原生结果表，也未回写管线。
2. **不是新模拟、不是新模型、不是新拟合。** 未调用任何仿真、未训练任何模型、未做任何回归或分段拟合。
3. **不是显著性检验。** 未计算 p 值，也未做置信区间或多重比较；表中任何数值都不支持「显著／不显著」的表述。
4. **不是阈值分析。** 第 3 节的低/高斜率比与降幅占比仅为两段平均斜率的相对描述，不得解释为阈值、拐点、临界特征值或分段点。
5. **供冷的斜率比不可用。** 供冷高值段斜率接近 0 并会变号（例：Beijing X_site 的 `Slope_high_Cooling` = +6.9e-4，`Slope_low_Cooling` = −7.2e-2，比值 −104.47；Shanghai BA 比值 −16.03）。分母过零使比值失去意义，供冷的 `Ratio_low_to_high_*` 与降幅占比不应报告为比值，只能看原始斜率。
6. **PAR 的 Spearman rho 接近 0，但不能读作「无效应」。** 相关系数为 0.0152–0.0562，而十分位极差达城市均值的 11%–28%（供热）。原因是 PAR 的档均值序列非单调，供热峰值一致出现在第 6 档，供冷峰值在 Beijing 为第 6 档、Shanghai 与 Guangzhou 为第 9 档。rho 描述的是线性单调趋势，对「中间档抬升」这种形状不敏感，故必须以十分位表为准，不能以 rho 否定 PAR 的作用。
7. **范围仅限 Rural 单情景。** 未纳入 UHI 情景，不得跨情景外推。
8. 三城各 2048 个样本为同一参数化设计样本集，档间差异不含抽样不确定性，故本表不提供、也不应推断总体推断结论。

## 7. 复现要点

输入文件按第 1 节路径只读打开；输出以独占创建方式写入（同名文件存在即中止，不覆盖）。分档顺序固定为「城市 → 特征（按 CSV 列序）→ 目标（Heating, Cooling）→ 档号」，排序均使用稳定排序，因此在同一份输入上重复运行结果逐位一致。
