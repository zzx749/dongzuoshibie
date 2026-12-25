# 护理动作数据集采集 / 标注 / 训练规范（V1）

> 目的：为第七阶段 7.3 护理动作分类（GRU/TCN）提供**真实标注数据**。没有真实标注数据与训练验证，不得声称已实现护理动作识别。

## 1. 动作类别（V1）
| 代码 | 名称 | 说明 |
|---|---|---|
| ASSIST_STAND | 起身协助 | 护工协助老人从坐/卧到站立 |
| ASSIST_WALK | 行走协助 | 护工搀扶/陪同老人行走 |
| ASSIST_TRANSFER | 转移协助 | 床↔椅/轮椅等位置转移 |
| ADJUST_SITTING | 坐姿调整 | 护工调整老人坐姿/体位 |
| ASSIST_TURN | 翻身协助 | 护工协助老人翻身 |
| UNKNOWN | 无法判定 | 低置信/不明确片段，不参与"动作类别"评估但保留 |

> 喂食、饮水、清洁、穿衣不在 V1 真实分类范围（V2，需结合物体检测）。

## 2. 视频采集要求
- 场景：真实养老照护环境（卧室/浴室/走廊），固定机位为主，可多视角各采一段。
- 分辨率 ≥ 720p；帧率 ≥ 25fps（至少覆盖 15/24/30fps）；光照稳定，避免逆光/严重过曝。
- 每段视频 ≥ 30 秒，含多个动作及动作之间的过渡；**护工与老人同时清晰入镜**（两人框宽均 ≥ 约 80px）。
- 记录：拍摄日期、机位、视角、场景、护工/老人编号（脱敏）。
- 初步数量建议（**需实验确认**）：每类 ≥ 200 个有效片段，且来自 ≥ 10 名不同护工、≥ 20 名不同老人、≥ 5 个不同场景/机位；类别不平衡需在采样/损失处理。

## 3. 拍摄与标注规范
- 片段切分：按动作起止切分（开始/结束各留 0.3~0.5s 余量）；一个片段只含一个主动作；过长动作可切子片段（各自标注）。
- 标注字段：`task_id`（或视频+起始/结束时间）、`start_frame`、`end_frame`、`label`、`group`、标注人、质量备注。
- 动作语义由业务方确认；边界不清/多人干扰/姿态质量差的片段标记低质量或丢弃。
- 双人标注：每个片段需对应已绑定且身份一致的护工/老人（CAREGIVER/ELDER）。
- 一致性：≥ 2 名标注员交叉抽检（建议 ≥ 10%），分歧仲裁。
- 原始视频与标注文件保存在本地受控目录，不入 Git。

## 4. 数据集构建（manifest → clips.npz）
1. 标注导出 `storage/action_dataset/manifest.json`：
   ```json
   {
     "dataset_version": "ds-v1.0",
     "clips": [
       {"task_id": 14, "start_frame": 100, "end_frame": 160, "label": "ADJUST_SITTING", "group": "video7_person1"},
       {"task_id": 14, "start_frame": 300, "end_frame": 360, "label": "ASSIST_STAND", "group": "video7_person1"}
     ]
   }
   ```
   `group` 用于分组划分（见第 5 节），建议按「原始视频 / 人员 / 场景」命名。
2. 运行构建脚本（backend 目录）：
   ```bash
   ../.venv/Scripts/python.exe build_action_dataset.py --manifest ../storage/action_dataset/manifest.json
   ```
   脚本从各任务的 `pose_frame` 读取护工/老人姿态（`observed/low_confidence`），提取 83 维特征并按时间戳重采样为固定 30 帧，输出 `storage/action_dataset/clips.npz` + `meta.json`。
   `clips.npz` 约定：`X` float32 `[N, T, D]`（T=`ACTION_FRAMES`，D=83）、`y` int64 `[N]`（`ACTION_CLASSES` 下标）、`groups` str `[N]`。

## 5. 训练 / 验证 / 测试划分（防数据泄漏）
- **必须按 `group`（人员/场景/原始视频）分组划分**（约 70%/15%/15%），**严禁**把同一段视频切出的相邻片段随机分到训练集和测试集。
- `train_action.py` 内置分组划分逻辑（`grouped_split`），无需手动切分。
- 测试集应包含未在训练中出现的护工/老人/场景。

## 6. 数据增强（训练侧）
- 特征层：尺度抖动、水平翻转（左右对称特征）、时序裁剪/变速、关键点噪声/随机遮挡模拟、类别平衡采样。
- 注意：增强仅作用于训练集，验证/测试保持原始。

## 7. 版本管理与质量检查
- 每次构建写出 `meta.json`：`dataset_version`、`classes`、片段数、各类别数量、分组数、构建时间。
- 质量检查：每类片段数、分组数量、缺失/低质量片段比例、关键点有效率（双人 available 帧 ≥ 70%）、标注一致性。
- 复核：随机抽查 10% 片段的视频画面与标签是否一致。

## 8. 隐私与授权
- 真实老人影像属敏感个人信息：必须取得机构与本人/监护人授权；仅本地安全存储；训练数据不随代码提交；对外展示需脱敏。

## 9. 训练与验收
```bash
../.venv/Scripts/python.exe train_action.py --arch gru --data ../storage/action_dataset/clips.npz
../.venv/Scripts/python.exe train_action.py --arch tcn --data ../storage/action_dataset/clips.npz
```
- GRU 与 TCN 通过小规模实验对比后择优；报告测试集 accuracy / macro-F1（按分组划分）。
- 模型保存 `storage/models/action_classifier.pt` + `action_classifier.json`（arch、classes、model_version、dataset_version、metrics）。
- 低置信（< `ACTION_CONF_THRESHOLD`）或 UNKNOWN → 输出 UNKNOWN，不强制归类。
- 只有训练完成且测试通过后，`/api/actions/config` 的 `available` 才为 true，`/api/tasks/{id}/actions/analyze` 才会产出 `action_event`。
