# 4.3 维护记录

## 2026-10-14 官方前端样本兼容修订

基于维护版 `569fc0d` 和用户提供的脱敏前端/请求报告，补充以下适配：

- 支持可选 `FANZHA_CHAT_KEY`，仅在聊天请求中发送 `X-Chat-Key`，不内置、公开或推导第三方密钥；未配置时保持原有行为。
- 检查官方已观察到的 `result` / `succeed` / `resultCode` 响应封装及其中一层业务状态，避免 HTTP 200 的业务失败被误当作成功。沿用 401 的受控刷新和 403 不自动刷新的策略，不递归解释任意业务数据中的 `code`。
- 保留原 README，增加配置说明与本地/上游 403 的区分方法。聊天正文、上下文策略、模式及音频接口不作未经验证的协议改动。

首次报告记录了 182 条请求，登录、用户信息与创建会话返回 200，但没有实际聊天请求或 403。后续报告已观察到带 `X-Chat-Key` 的普通文本聊天成功：108 个 SSE 事件，101 段有效正文，共 351 字，最终通过 `data.type="answer"` 中的 `exec_elapsed_secs` 标记完成，没有 `[DONE]`。增加该完成标志的识别，避免 `UPSTREAM_REQUIRE_DONE=true` 将真实成功响应误报为 502；有限、非负的零耗时同样有效，非答案节点的耗时字段不作为完成依据。

两份报告均未出现 403，故缺少 `X-Chat-Key` 尚不能认定为 403 的已验证根因。后续报告只证明用户环境下官方网页普通聊天成功，不等同于代理、深度模式或音频的真实上游验收。提交和回归测试不包含用户报告、官方前端源码或真实凭证，使用合成结构验证；真实采集流仅在本地内存中回放到解析器。当前运行环境无法直连官方上游，反代实际聊天验收仍需在可访问官网的用户环境完成。

## 原维护范围

本次仅维护 Ghostdehole/fanzha-ai-proxy，以 71aee9c 为基线。全部回归测试使用模拟上游，无真实账号/配额调用。

| 原问题 | 修复 | 回归覆盖 |
| --- | --- | --- |
| 首句哈希导致会话/账号混用 | 每个请求独立会话，携带完整有序历史 | test_chat、test_client |
| 编辑分支、导入历史和重启后上下文不一致 | 客户端历史作为唯一来源；角色文本编码 | test_chat |
| 创建会话失败后伪造 UUID | 严格检查成功数据和会话 ID | test_client |
| 全局缓存锁阻塞其他会话、缓存无清理 | 移除隐式会话缓存和全局创建锁 | test_client |
| 续期覆盖不全、聊天使用旧令牌 | 统一请求认证处理，动态选择服务器最新令牌 | test_client、test_chat |
| 并发重复刷新、失败后刷新风暴 | 锁内双检、一次重试、5 秒失败冷却 | test_client |
| 外部账号误用服务器 Refresh Token | 显式区分服务器令牌与外部令牌 | test_client、test_security |
| 刷新后重启丢失轮换凭证 | 可选、绑定配置的原子状态文件 | test_client |
| 无独立代理鉴权、任意跨域 | 本机兼容；远程要求代理密钥、显式 Origin | test_security |
| 500/401 被包装成 200 或空回复 | 统一安全错误和明确状态；流内失败无正常 stop | test_client、test_chat |
| SSE 简单按行丢失多行帧/元数据误当文本 | 有界增量解析、UTF-8/CRLF/BOM/多行/心跳支持 | test_chat |
| 断开/取消后可能泄漏上游连接 | 预读流与响应关闭均覆盖取消路径 | test_client、test_chat |
| 类型、未知能力、模型名未验证 | 明确校验；精确模型映射；不支持参数返回 400 | test_chat、test_audio |
| 温度和 token 上限被忽略、用量伪造 | 透传支持参数；不提供虚假的 token 数量 | test_chat |
| 上传和响应无界 | 整请求/单音频/文本/上游响应限额 | test_security、test_audio、test_client、test_chat |
| 语音长句不切分、丢失失败片段 | 150 字符硬分片，所有片段严格成功 | test_audio、test_client |
| 损坏、异参数 WAV 静默拼接 | 检查 RIFF、PCM 格式与帧长度，整次失败 | test_audio |
| 格式/语速参数静默忽略 | 仅支持能力明确列出，其余返回 400 | test_audio |
| 看板超时误报正常、HTML 注入 | 状态未知、错误状态、转义、nonce CSP | test_dashboard |
| Token/提示词/异常正文泄露 | 去掉凭证预览和提示词日志，统一脱敏错误 | test_security、test_client、test_audio |
| NaN/Infinity/非法 Unicode 等边界 | 严格上游 JSON及安全错误编码 | test_client、test_chat、test_dashboard、test_security |
| 测试被 gitignore 排除、无 CI | 保留 tests/，新增测试依赖及 CI 矩阵 | 全套测试 |

## 兼容性与真实上游验证边界

- 路径、四种问答模式、gpt-4o-mini 别名、六种语音、流式/非流式、ASR 和看板保持。
- 占位 Key 只在本机未配置代理密钥时兼容；远程调用需配置 PROXY_API_KEY。
- 多轮历史改为文本角色模拟，不能声称等同原生 messages 协议。真实上游对完整历史和附件关联的接受情况仍需有权账号实测。
- 此前被静默忽略的参数现在可能返回 400；检查客户端默认输出格式、语速、工具调用和高级参数。
- TTS 保持 WAV，不新增转码；标准音色名称映射 mandarin，不代表真实相应音色。
- 上游没有可靠 token 用量，因此不再返回字符数冒充 token。
- 正常 EOF 的静默截断无法无条件识别。UPSTREAM_REQUIRE_DONE 严格模式仅在已确认上游终止协议时启用。
- 不自动重放已产生文本的聊天，也不针对普通网络失败/限流无限重试。
- 仅支持单进程管理同一套轮换凭证；未实现分布式刷新锁或多副本协调。
- 上游接口是否仍可用、实际模型质量、额度规则和音频/图片解码能力不由模拟测试证明。

## 本地补丁（2026-12-05）：深度模式改为同会话两步请求

- 现象：`fanzha-ai-deep` / `fanzha-ai-en-deep` 单轮调用只返回「请先获取简版回答后，再查看详细回答」；带助手历史调用返回 502。
- 原因：上游 `answer_mode=detailed` + `params.special_type=xxhd` 是对**同一会话中已有简版回答**的二次展开；代理每次请求新建会话，因此没有可展开对象。
- 处理：`routers/chat.py` 新增 `_warm_up_brief_answer()`。深度模型先在同一 `session_id` 以 `stream=True`、`is_deep_mode=False` 正常提问并读完（`aread()`）丢弃简版内容，再发起 `xxhd` 详情请求，详情结果照常流式返回客户端。简版失败只记 warning，不阻断详情请求的真实错误。
- 注意：深度模型现在每次请求消耗上游两条问答额度（简版 + 详情），耗时约为标准模式的两倍；标准/英文非深度模式不受影响。
- 验证：`fanzha-ai` 标准模式 200 正常；`fanzha-ai-deep` 流式 200，返回真实研判正文（非提示语），`finish_reason=stop`。

## 本地新增（2026-12-05）：浏览器对话页 `/chat`

- 新增 `templates/chat.html` 与 `routers/webchat.py`；`main.py` 注册 `webchat_router`。
- `GET /chat`：经 `check_proxy_access` 鉴权后返回页面，使用一次性 nonce 的 CSP（`script-src`/`style-src` 均限 nonce，`connect-src 'self'`），不引入任何外部 CDN。
- `GET /`：Accept 含 `text/html` 时 307 跳转 `/chat`，其余（含 curl、监控探针）继续返回原有 JSON 存活信息，向后兼容。
- 页面能力：模型切换、SSE 流式渲染、停止/复制、Markdown 轻量渲染（先转义后处理行内语法，杜绝 HTML 注入）、`localStorage` 历史、主题切换、`/usage` 配额徽标。
- `/usage` 看板新增「Chat」入口链接；看板 i18n 字典未含 `chatBtn` 时保留原文，不影响现有语言切换。
- 鉴权：启用 `PROXY_API_KEY` 时浏览器无法附带请求头，`/chat` 返回专门的 401 说明页，不泄露令牌信息。
- 验证：Playwright（Edge headless）实测首屏渲染、真实对话流式回答、配额读取、刷新恢复历史、暗色主题，控制台无报错。

## 本地新增（2026-12-05）：聊天 403 自动重试

- 现象：`POST /api/ai/chat?type=0` 偶发 403，同账号 `create_session`、usage 均 200；直连复测带/不带 `X-Chat-Key` 都返回 200，说明不是密钥或令牌失效，而是上游风控抖动。
- 处理：`routers/chat.py` 的 `chat_completions` 把「建会话 + 首帧」封装为 `open_stream()`；首帧抛 403 时打 warning，换新会话重试一次，其余错误码不重试。同会话已被风控标记，复用无意义。
- 前端：`templates/chat.html` 按状态码给差异化提示（403 风控/401 令牌/429 额度/502·504 网络），不再统一显示「检查 start.bat」。
- 验证：本地假上游（首次 chat 403、第二次 SSE）跑通：403 → warning → 新会话 → 200，返回「重试之后成功了。」；真实上游连续两问均 200。
