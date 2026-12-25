# 基于人体目标检测的照护动作识别系统 V1.0

基于 NVIDIA RTX 5060 Laptop GPU 的本地视频 / 摄像头人员检测与多目标跟踪系统。
已实现完整链路：视频上传 / 摄像头接入 → YOLO 人员检测 → ByteTrack 目标跟踪（持续 ID）→ 结果保存 → 前端可视化。

## 技术栈

- 后端：FastAPI + SQLAlchemy + SQLite + OpenCV + PyTorch + Ultralytics YOLO（内置 ByteTrack）
- 前端：Vue 3 + TypeScript + Vite + Element Plus + Pinia

## 目录结构

```
dongzuoshibie/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口
│   │   ├── core/config.py       # 配置（路径 / GPU / 模型 / DB / 上传 / 摄像头）
│   │   ├── db/                  # 数据库引擎与会话
│   │   ├── models/              # ORM 模型（含 interaction_record / pose_frame / frame_quality / action_event）
│   │   ├── schemas/             # Pydantic 出入参
│   │   ├── api/v1/              # system/detector/videos/tasks/cameras/persons/care-orders/bindings/interactions/pose/quality/actions
│   │   ├── services/            # 视频源、detector、tracker、camera、camera_detect、interaction、pose_extractor、frame_quality、action_features、action_classifier、storage
│   │   └── workers/             # video_task 后台检测（含交互判定）+ task_manager
│   ├── train_action.py          # 动作分类训练脚本（需真实标注数据）
│   ├── build_action_dataset.py  # 标注 manifest → clips.npz
│   ├── requirements.txt
│   ├── .env.example             # 配置模板
│   └── tests/                   # 单元/集成/性能测试
├── docs/
│   ├── 系统说明书.md            # 系统说明书（痛点/技术栈/功能/界面截图/使用流程）
│   ├── screenshots/             # 界面截图（系统说明书引用）
│   └── action_dataset_spec.md   # 护理动作数据集采集/标注/训练规范（V1）
├── frontend/                    # Vue 3 + TS 前端
│   └── src/
│       ├── views/               # 视频管理/视频检测/摄像头监测/摄像头检测/人员档案/工单/绑定/交互/姿态
│       ├── api/  stores/  router/
├── storage/                     # 运行期数据（gitignore）
│   ├── videos/  results/  models/  db/
└── README.md
```

## 环境要求

- Windows 11，Python 3.14（项目固定使用 `.venv`）
- NVIDIA RTX 5060 Laptop GPU（8GB），CUDA 13.0
- Node.js ≥ 18，npm

## 安装

```bash
# 后端依赖
./.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
cp backend/.env.example backend/.env

# 前端依赖
cd frontend && npm install
```

## 启动

```bash
# 后端（端口 8000）
./.venv/Scripts/python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000

# 前端（端口 5173，已代理 /api 到后端）
cd frontend && npm run dev
```

访问 http://127.0.0.1:5173
接口文档：http://127.0.0.1:8000/docs

## 主要接口

| 接口 | 说明 |
|---|---|
| `POST /api/videos/upload` | 流式上传 + 校验 + 元数据解析入库 |
| `GET /api/videos` / `GET /api/videos/{id}` | 列表 / 详情 |
| `GET /api/videos/{id}/preview` | 原生文件流播放（Range 支持拖动/暂停） |
| `DELETE /api/videos/{id}` | 删除（运行中任务返回 409） |
| `GET /api/cameras` | 探测本机摄像头 |
| `POST /api/cameras/test` | 指定摄像头返回真实帧 |
| `GET /api/cameras/{index}/preview` | MJPEG 实时预览流 |
| `POST /api/cameras/{index}/stop` | 停止并释放摄像头 |
| `GET /api/detector/status` | 模型/GPU/推理设备状态（触发懒加载） |
| `GET/POST/PUT/DELETE /api/persons` | 人员档案（护工/老人，搜索、软停用） |
| `GET/POST/PUT /api/care-orders` | 照护工单 CRUD、状态机 |
| `POST /api/care-orders/{id}/link-video` | 工单关联视频 |
| `GET /api/care-orders/{id}/identity-status` | 工单身份确认状态（护工/老人绑定 + 未绑定 ID） |
| `GET /api/care-orders/{id}/logs` | 工单重要变更日志 |
| `GET/POST /api/tasks/{id}/bindings` | 身份绑定查询 / 创建（事务 + 业务规则校验） |
| `PUT /api/tasks/{id}/bindings/{bid}` | 重新绑定（历史保留） |
| `POST /api/tasks/{id}/bindings/{bid}/release` | 解除绑定 |
| `GET /api/interactions/config` | 交互算法参数与版本 |
| `GET /api/tasks/{id}/interactions` | 交互记录列表（状态/帧号/时间筛选 + 分页） |
| `GET /api/tasks/{id}/frames/{fi}/interaction` | 单帧交互结果 |
| `GET /api/tasks/{id}/interactions/summary` | 交互状态统计（帧数 + 按时间戳计算的时长） |
| `POST /api/tasks/{id}/interactions/analyze` | 幂等重算交互（复用已存检测数据，事务原子替换） |
| `GET /api/pose/config` | 姿态模型与提取参数 |
| `GET /api/tasks/{id}/pose` | 姿态关键点列表（人员/帧/质量筛选+分页） |
| `GET /api/tasks/{id}/frames/{fi}/pose` | 单帧护工/老人姿态记录 |
| `POST /api/tasks/{id}/pose/analyze` | 姿态重提取（复用已存检测 bbox + 重读视频帧，原子替换） |
| `GET /api/quality/config` | 低质帧处理参数 |
| `GET /api/tasks/{id}/quality` | 帧质量列表（可信/不可信筛选+分页） |
| `GET /api/tasks/{id}/frames/{fi}/quality` | 单帧质量（分值/原因/插值结果） |
| `GET /api/tasks/{id}/quality/summary` | 质量统计（可信/不可信/插值数、平均分、原因分布） |
| `POST /api/tasks/{id}/quality/analyze` | 帧质量重算 + 不可信帧相邻帧插值（原子替换） |
| `GET /api/actions/config` | 动作分类模型状态/类别/参数（未训练时 available=false） |
| `GET /api/tasks/{id}/actions` | 动作事件列表（actor/target 身份） |
| `GET /api/tasks/{id}/actions/summary` | 动作统计 |
| `POST /api/tasks/{id}/actions/analyze` | 交互触发动作分析（无已训练模型时返回 400 MODEL_NOT_TRAINED） |
| `POST /api/tasks/detect` | 创建并启动视频检测任务 |
| `GET /api/tasks` / `GET /api/tasks/{id}` | 任务列表 / 状态进度 |
| `GET /api/tasks/{id}/detections` | 逐帧检测+跟踪结果（帧号/时间戳/人数/框/置信度/track_id/耗时） |
| `GET /api/tasks/{id}/tracks` | 任务内人员跟踪统计（track_id/首尾帧/帧数/最高置信度） |
| `GET /api/tasks/{id}/tracks/{track_id}` | 单个人员的完整轨迹（帧号/时间戳/置信度/坐标） |
| `GET /api/tasks/{id}/frames/{fi}/tracks` | 指定帧内所有可见跟踪人员 |
| `POST /api/tasks/{id}/pause` / `resume` / `stop` | 暂停 / 继续 / 停止任务 |
| `GET /api/cameras/{index}/detect` | 摄像头实时检测 MJPEG 标注流 |
| `GET /api/cameras/{index}/detect-stats` | 摄像头检测实时统计（人数/耗时/FPS） |
| `POST /api/cameras/{index}/detect-stop` | 停止摄像头检测并释放资源 |
| `POST /api/cameras/{index}/record/start` | 开始录制摄像头视频（自动释放预览占用） |
| `GET /api/cameras/{index}/record/status` | 录制状态（帧数/时长/分辨率/帧率） |
| `GET /api/cameras/{index}/record/frame` | 录制中最新一帧 JPEG（页面实时预览） |
| `POST /api/cameras/{index}/record/stop` | 停止录制 → ffmpeg 转码 H.264 MP4 → 校验并登记为视频源（可在视频检测中分析） |
| `GET /api/system/status` / `GET /api/health` | 系统状态 / 健康检查 |

## 测试

```bash
# 冒烟测试（配置 + 建表 + 增删查）
./.venv/Scripts/python.exe backend/tests/smoke_test.py

# 视频源服务测试（逐帧/时间戳/EOF/定位/资源释放）
./.venv/Scripts/python.exe backend/tests/test_video_source.py <视频路径>

# 前端类型检查 + 构建
cd frontend && npm run build
```

## 开发进度

- [x] 第一步：目录结构 / 配置 / 后端基础框架 / 数据库
- [x] 第二步：视频上传、视频信息解析、逐帧读取、摄像头接入、前端视频管理与预览
- [x] 第三步：YOLO 人员检测（GPU 推理 + 视频检测任务 + 摄像头实时检测 + 前端展示）
- [x] 第四步：ByteTrack 多目标跟踪（持续 ID / 轨迹查询 / 前端 ID 与轨迹展示）
- [x] 第五步：护工与老人身份档案、照护工单、track_id 人工绑定与身份确认
- [x] 第六步：护工与老人交互状态判定（接近/接触候选/分离/未知，状态平滑 + 真实视频分析）
- [x] 第七阶段 7.1：人体姿态关键点提取（YOLOv8n-Pose 裁剪式 + 坐标映射 + 17×3 落库 + 骨架展示 + 性能实测）
- [x] 低质帧处理：遮挡>50% / 模糊 / 过曝判定 → 不可信标记 → 相邻帧插值补全 → 质量分值（worker + API + 前端）
- [x] 7.2 运动特征：归一化骨骼+关节角度+相对姿态+时间重采样（83 维特征，兼容不同 FPS/丢帧）
- [x] 7.3 动作分类基础设施：GRU/TCN 模型结构、训练脚本（分组划分防泄漏）、`action_event`（actor/target）、交互触发动作 API；**模型未训练时明确不可用，不输出动作结果**
- [x] 数据集采集/标注规范文档 + 数据集构建脚本（manifest → clips.npz）；前端动作事件展示（模型可用后启用）；跟踪外观特征匹配（BoT-SORT + HSV 直方图，可回退 ByteTrack）
- [x] 外观匹配对比评估（ByteTrack vs BoT-SORT+外观）；低质帧质量分值接入下游过滤；训练分组划分防泄漏测试
- [x] 公开数据原型（HHI-Assist 双人骨架）：422 takes → 2138 窗口；GRU 测试集(未见配对) acc=0.711/macro-F1=0.701（TCN 0.695/0.660）；模型存 `storage/models/prototype/`，**未启用为 V1 正式模型（available 仍 false）**
- [x] 摄像头录制：页面开始/停止录制并保存为 H.264 MP4 视频源（imageio-ffmpeg 内置 ffmpeg libx264 转码，浏览器可播放），保存后可直接前往「视频检测」分析
- [ ] 待办：真实标注护理动作数据集采集与训练（V1 五类完整动作识别；当前动作分类正式能力仍为未训练）
- [ ] 第七步：前后端联调验收

## 说明

- `storage/`（视频、模型、数据库、结果）与 `node_modules/` 均已加入 `.gitignore`，不会提交到 Git
- 中文文件名自动还原并安全落盘（磁盘文件使用 uuid 命名）
- 视频预览与上传均为流式处理，不把整个文件加载进内存
- 摄像头为 MJPEG 实时流，停止后自动释放资源
- 摄像头录制先以 mp4v 写入临时文件，停止后经 `imageio-ffmpeg` 自带的 ffmpeg（libx264，yuv420p + faststart）转码为 H.264 MP4 并登记为普通本地视频源；转码不可用时保留 mp4v 兜底
- 模型权重 `yolov8n.pt` 位于 `storage/models/yolov8n.pt`，首次运行自动下载，之后从本地加载
- 推理默认使用 GPU（RTX 5060），`backend/.env` 可配置 `DEVICE`、`MODEL_IMGSZ`（640）、`MODEL_HALF`（FP16）
- 当前仅检测 COCO `person` 类，不做护工/老人身份识别（后续阶段实现）
- 跟踪采用 Ultralytics **BoT-SORT（IoU + 外观特征匹配 + 卡尔曼运动）**：外观特征为检测框裁剪的 HSV 颜色直方图（128 维，L2 归一化），经 `update(feats=...)` 参与关联；`TRACKER_TYPE=bytetrack` 可回退纯 ByteTrack。每个视频任务 / 摄像头会话独立跟踪器实例，任务间不共享状态
- 外观匹配对比评估（`tests/eval_tracker_appearance.py`，真实 sintel 前 300 帧）：ByteTrack 5 条轨迹/短轨迹(≤2帧) 2 条/平均长 25.0 → BoT-SORT+外观 4 条/短轨迹 0 条/平均长 34.8（碎片化减少）；单人场景 video7 两者一致（各 1 条）
- 低质帧质量分值下游过滤：动作分析（`actions/analyze`）与数据集构建（`build_action_dataset.py`）会跳过 `frame_quality.is_trusted=False` 的不可信帧
- 护理动作数据集：规范见 `docs/action_dataset_spec.md`；标注导出 `manifest.json` → `backend/build_action_dataset.py` 构建 `clips.npz`；训练 `backend/train_action.py`（GRU/TCN，分组划分防泄漏）；无真实标注数据时不训练、不输出动作结果
- **公开数据原型（HHI-Assist）**：`backend/prepare_hhi_prototype.py` 下载 HHI-Assist（EPFL，CC BY-NC-SA 4.0，mocap BVH 骨架）→ 自实现 BVH 前向运动学 → 映射 COCO-17（13 有效点，矢状面 X,-Y 投影）→ 83 维特征 → 窗口(2s/步长1s/30帧) → `storage/action_dataset_prototype/clips_hhi.npz`。任务映射：FullAssist/Hug/SideAssist/Lever → `ASSIST_STAND_FULL/HUG/SIDE/LEVER`（均为**起身协助**扶助方式；公开数据仅覆盖此类）。**模型保存于 `storage/models/prototype/`，默认未启用（`available=false`）。**启用原型演示：在 `backend/.env` 设置 `ACTION_MODEL_DIR=storage/models/prototype/gru`（或 `tcn`），重启后 `available=true`、`prototype=true`，接口/前端显示「原型模型」警示（非 V1 正式护理动作模型）；留空即恢复 V1 正式状态（未训练）。
- 测试数据隔离：`backend/scripts/clean_test_data.py`（默认 dry-run 仅列出测试人员/工单/任务及派生记录；加 `--apply` 才删除；不自动执行）。
- `track_id` 是会话内临时编号：不同视频 / 摄像头会话之间不保证一致，不代表人员档案 ID
- 身份绑定：`track_id`（视频跟踪编号）→ `person_id`（人员档案）→ `role`（护工/老人），三者不可混用；绑定为人工确认，不做自动人脸/身份识别
- **绑定一致性**：任务关联工单时，护工角色只能绑定工单指定护工、老人角色只能绑定工单指定老人，否则后端拒绝；工单状态 COMPLETED 要求「两个角色均有效绑定且绑定人=工单指定人」，解绑/重绑仅按当前有效绑定计算，RELEASED 历史不计入
- 更换护工/老人流程：先解除相应角色绑定 → 修改工单人员 → 重新绑定；已有效绑定或已完成的工单不允许直接修改身份关系
- **交互状态判定**：基于护工/老人的 track_id 与 bbox，计算中心距离/归一化距离/边框距离/IoU/相对方位；状态机输出 SEPARATED / APPROACHING / CONTACT（接触候选）/ UNKNOWN。`CONTACT` 仅表示视觉空间上的接触候选，不代表真实身体接触（无姿态关键点支撑时不宣称）。
- 平滑与防抖：连续帧确认 + 滞回阈值 + 归一化距离趋势（接近需距离递减）；短暂丢失容忍期内保留预测状态（`is_observed=False, quality_status=predicted`），超时转 UNKNOWN。
- 交互重算（`POST analyze`）复用已存检测数据、幂等原子替换（单事务删旧插新），不重跑 YOLO、不影响 detection 数据；每任务独立分析器与重算锁。
- **姿态关键点（7.1）**：保留 YOLOv8n 检测 + ByteTrack，对绑定护工/老人 bbox **裁剪扩展→yolov8n-pose 推理→按 IoU 匹配姿态框与指定 bbox→关键点映射回原视频坐标**；裁剪区含他人时只取与指定 bbox 匹配者，匹配失败/过小/无人→标记 missing/low_quality，不挪用他人关键点。
- `pose_frame` 每帧每人一条（护工/老人各一），含 17×3 关键点、`keypoint_valid_mask`、quality_status、coordinate_space=original、`UNIQUE(task_id, track_id, frame_index)`；目标缺失也保存 missing 记录。
- 动作分类模型尚未训练：前端「姿态与动作分析」页明确显示动作模型暂不可用，不输出虚假动作结论。
- **低质帧处理**：模糊（Laplacian 方差<阈值）、过曝（高亮像素占比>阈值）、遮挡（目标框被其他检测框覆盖>50%）→ `is_trusted=False` 并记录 reasons；`quality_score` 0-100 供下游过滤；不可信帧用相邻可信帧的已观测姿态关键点线性插值补全（`interpolated_keypoints`，不改原始 pose 记录）。参数集中配置于 `backend/.env`。
- **动作分类（7.3）**：V1 动作类别 `ASSIST_STAND/ASSIST_WALK/ASSIST_TRANSFER/ADJUST_SITTING/ASSIST_TURN/UNKNOWN`；特征 83 维（归一化骨骼 17×2 + 肘/膝/躯干角 + 双人相对 5 维），按时间戳均匀重采样为固定 30 帧窗口；GRU/TCN 两种结构，模型文件 `storage/models/action_classifier.pt` + 元数据 `action_classifier.json`。**没有真实标注数据训练的模型时，`available=false`、`analyze` 返回 `MODEL_NOT_TRAINED`，前端明确显示"尚未训练"，不输出任何动作结果。**训练：`../.venv/Scripts/python.exe backend/train_action.py --arch gru|tcn --data storage/action_dataset/clips.npz`（npz 需含 `X[N,T,D]/y[N]/groups[N]`，按分组划分训练/验证/测试防泄漏；`--out-dir` 可指定模型输出目录，默认 `storage/models`）。
- 人员档案为软删除（停用），历史工单与绑定记录不级联删除
- 工单状态自动流转：CREATED→VIDEO_LINKED→ANALYZING→BINDING_PENDING→COMPLETED（或 CANCELLED）
- 当前未实现用户权限认证：绑定记录仅记录 `bound_by` 操作人文本，后端业务规则校验均已实现
- ByteTrack 参数（track_buffer / match_thresh 等）集中配置于 `backend/.env`
- 所有存储路径可通过 `backend/.env` 修改
