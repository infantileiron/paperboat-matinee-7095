# 纸舟童剧场·晨场验票节拍异常分流

纸舟童剧场三班入口值守队按 5 分钟汇总验票端日志，只记录读码时延、重扫和回执时延。原先人工看平均耗时会漏掉局部异常，换入口误触发并常把操作引导问题派给网络维护。本服务交付分入口类别的指引复核、链路复查及联合复演工单。

## 业务流程

1. 08:30 汇总 5 分钟窗口记录，导出 paperboat-matinee-windows.csv。
2. 08:40 确认固定扶栏和移动引导两套布置类型与历史场次。
3. 08:50 用排演历史拟合 LOF，分场次校准当前候核窗口参考值。
4. 09:05 查看 PM-02 的读码与重扫证据，准备回看入口提示牌。
5. 09:08 对 PM-03 复查链路回执并为 PM-05 保留补参考任务。
6. 09:15 按当班工单签发结果，低样本窗口安排补采。

以设备布置类别分层，基于独立演出场次切分拟合与校准样本。中位数和分位距缩放后用 LOF novelty 模式评估新窗口，校准评分尾部分位设门线，再用偏离程度区分读码环节和回执环节。输入为非个人的区间汇总，结果只给值守人员复核。

### 参考场次与校准的稳定性

- 场次按名称加入盐值哈希分折，不按文件中的排序位置。晚到的排演记录补入后，既有场次仍留在原来的拟合或校准折，已出结果窗口的档位不会因新资料整体重排而跳动。
- 校准参考由各独立场次的中位数构成，每个场次同等计权。某个场次后来补录 5 分钟窗口时，只改变该场次的中位数，不会按窗口条数放大某个场次的影响；门线按各场次尾部分位取中位数。
- 布景样本少于最低拟合/校准条数时，才按哈希次序补折，保证仍能出结果；各入口独立场次达到要求后，新资料照常进入拟合与校准，用于校准的场次数随资料更新而增加。
- 单个场次整体偏离同类样本（如整场读码和回执都异常）时，按场次间中位与 MAD 判定并列入 `excluded_shows`，不参与拟合和校准，该场次在明细中可被单独认出，也不会拖大参考距而掩盖其余窗口的异常。

### 同日重跑

同一 `dataset_id` 与同一 `options` 的提交按内容哈希去重；两班同时补录或重跑时，峰回的 run 相同，不会为同一晨场另出第二张分流表。失败 run 会释放去重键，修正输入后可重新提交。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19548/healthz
```

示例配置启用模拟数据，适用于 localhost。API 文档位于
`http://127.0.0.1:19548/docs`。Python 必须为 **3.11.2**。
五个服务使用同一套 Compose，FastAPI 和计算 worker 共用 Python 镜像，
NGINX 提供本机 HTTP 入口，PostgreSQL 保存数据版本、计算和签审，Redis 提供 worker 唤醒与登录限流。

| 角色 | 演示账号 | 操作 |
|---|---|---|
| analyst | analyst@demo.local | 上传 CSV，提交异步计算 |
| reviewer | reviewer@demo.local | 查看审计，复核签发或退回 |
| viewer | viewer@demo.local | 查看数据、结果及签发清单 |

密码均为 `Yangfan-demo-2026`。通过 `POST /api/auth/login` 取得 JWT，
其余业务请求设置 `Authorization: Bearer <token>`。
`docker compose exec -T backend python -m scripts.seed_demo` 可重复初始化演示账号和快照。
独立部署时更新 `JWT_SECRET`、`DB_PASSWORD`，并将 `SEED_DEMO` 设为 `false`。

## 接口

| 流程 | 请求 |
|---|---|
| 读取字段与业务说明 | `GET /api/profile` |
| 读取样本版本和记录 | `GET /api/datasets`、`GET /api/datasets/{dataset_id}/rows` |
| 导入版本 | `POST /api/datasets`，请求体 UTF-8 CSV，头 `Content-Type: text/csv` 与 `X-Dataset-Name` |
| 提交计算 | `POST /api/runs`，JSON 为 `{"dataset_id":"…","options":{}}` |
| 轮询实算和查阅交接清单 | `GET /api/runs/{run_id}`、`GET /api/plans/{run_id}` |
| 记录复核 | `POST /api/plans/{run_id}/review`，JSON 为 `{"decision":"approved","note":"已核对明细"}`，退回用 `returned` |
| 导出已签发的工作清单 | `GET /api/plans/{run_id}/export` |

同一 `dataset_id` 与同一 `options` 重复提交时，`POST /api/runs` 仍返回 202，但返回已有 run 的 `id` 且 `created` 为 `false`；只有新 run 才唤醒 worker。

## 性能

以 4,000 条汇总窗口整批计算实测：纯计算约 0.26 秒，经 API 上传、worker 实算到可查询结果约 0.34 秒，整批峰值内存约 121 MiB（含解释器与依赖约 120 MiB 基线）。均在 90 秒和 256 MiB 上限内。

数据导入按内容哈希去重。CSV 须包含下列字段和唯一的 `case_id`。
`cohort` 接受 `history`（参考或训练）和 `candidate`（待计算）。

| 字段 | 类型 |
|---|---|
| `setup` | category |
| `performance` | category |
| `scan_count` | number |
| `camera_p90_ms` | number |
| `ack_p90_ms` | number |
| `retry_count` | number |

## 模型参数

- `tail_fraction` 独立校准尾部分位 0.03 至 0.25，默认 0.08
- `min_scans` 每候核窗口最少 8 至 40 笔，默认 12

计算状态为 `queued`、`running`、`succeeded`、`failed`。
计算失败通过 run 的 `error` 返回，修正输入后可提交新 run。
种子由 `backend/src/business/demo.py` 生成，模型拟合与业务分流位于 `backend/src/business/`。
底层 API、存储和签审在 `backend/src/`，镜像启动与演示数据初始化位于 `backend/`。
本地开发可在 `backend/` 下安装 `requirements.txt`，设置 Compose 中的四个连接及认证变量并运行
`uvicorn src.main:app` 和 `python -m src.worker`。

停止栈用 `docker compose down`。项目采用 [MIT](LICENSE)。
