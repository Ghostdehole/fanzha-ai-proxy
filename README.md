# 国家反诈 AI 代理 · fanzha-ai-proxy

在本机浏览器里进行反诈问答、查看当前上游账户的完整对话历史、用语音提问或朗读回复。项目也将同一套能力提供给支持自定义 OpenAI 兼容地址的客户端。问答、语音和账户数据均由已配置的上游处理。使用网页无需配置其他模型或语音服务。

## 快速开始

准备 Python 3.9 或更高版本。首次使用可以下载仓库压缩包并解压，也可以用 Git 取得源码。

```bash
git clone https://github.com/Ghostdehole/fanzha-ai-proxy.git
cd fanzha-ai-proxy
```

以下命令都在含有 `main.py` 的项目根目录运行。已有配置和虚拟环境的用户可直接启动服务。

**Windows · PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
```

打开根目录的 `.env`，将平台授权给本人使用的访问凭证填入 `FANZHA_ACCESS_TOKEN`。需要自动续期时再填 `FANZHA_REFRESH_TOKEN`。示例将这些值留空。Windows 用户可在资源管理器中显示文件扩展名，确认文件名是 `.env`，以免误存为 `.env.txt`。

双击 **start.bat**，或在 PowerShell 运行 `.\start.bat`。看到启动信息后，保持窗口打开，进入[本机聊天页](http://127.0.0.1:8088/chat)。脚本使用项目中的 `.venv\Scripts\python.exe`，并读取配置里的端口。如果已有进程监听该端口，脚本会列出进程，选 `N` 可保留它并退出本次启动。

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
# 填好本人的账户配置后启动
python main.py
```

默认地址为 `http://127.0.0.1:8088`。修改 `PORT` 后请使用新端口，并在修改 `.env` 后重启服务。`/health` 可确认本地进程是否运行。要验证实际账户连接，请打开[用量与账户](http://127.0.0.1:8088/usage)。

## 使用聊天页

### 提问与流式回复

在输入框右下角、发送按钮左侧选择「标准问答」「深度研判」或对应的英文模式。按 **Enter** 发送，**Shift + Enter** 换行。深度模式会在同一个上游会话中先生成简版，再请求详细回答，完整执行会使用两次上游提问额度。日常只需一次回答时可选标准模式。

新对话会从 [256 组内置欢迎语](templates/chat-welcomes.json)中随机选一组，每个标题都配有对应的副标题。刷新页面会接着本轮进度抽取，全部展示后再开始下一轮，两轮交界也不会连续出现同一组。轮换进度保存在浏览器中，不消耗提问额度。

回复按屏幕刷新节奏追加，结束后排版为 Markdown。向上滚动可阅读前文，点「停止」能留下已经收到的部分。顶部显示本周期的实际剩余次数，进入页面、请求结束或页面重新可见时会重新查询。查不到时显示「额度暂不可用」。

### 查看、继续和删除账户对话

打开聊天页后，侧栏会向官方接口逐页读取当前账户的全部会话，包括在其他设备上创建的会话。按标题搜索，点开记录即可读取完整问答。同一条回复有不同的简版和详细版时，在同一气泡中切换即可。新生成的深度回复先展示详细版。打开历史时，标准问答和 English 默认简版，中文或英文的深度模式默认详细版。切换模型也会改用相应的已有版本，复制和朗读都作用于当前显示的文字。查看其他版本不会产生新的问答请求。侧栏的「刷新」可重新查询，分页中途失败时会提示列表尚未完整。升级后首次打开聊天页，会清除旧版本留在此浏览器中的会话副本，保留主题等偏好。官方账户记录不受这项本地清理影响。

打开任意账户对话后，在页面底部直接输入下一条问题。新问答会追加到这条官方会话，其他设备刷新同一条记录即可查看。点「新对话」后，首次发送会创建新的官方会话，后续提问继续使用它。

在侧栏右键点击一条对话，或使用对应的菜单按钮，可以删除该条记录。批量操作时点「管理」，勾选记录，再点「删除所选」。请在确认框中核对所选记录。确认后会实际删除官方账户中的对话，其他设备刷新后也会看到变化。页面会重新查询官方列表核对结果，部分失败时按反馈处理相应记录。

### 语音输入与回复朗读

- 点**语音输入**开始录音，再点一次结束并转写，也可以用回形针上传音频。识别文字会追加到输入框，修改后按 Enter 发送。录音需要麦克风权限，以及浏览器支持的本机回环地址或 HTTPS。
- 在**朗读设置**选择手动朗读、自动朗读新回复或关闭。默认手动。自动模式只朗读当前可见对话中新完成的回复，历史回复可以手动播放。关闭朗读后仍可语音输入。
- 音色可跟随模型语言，也可指定普通话、上海话、东北话、广西话、重庆话或英语。同一会话、同一条回复、相同文字及音色会复用已缓存的语音。在这个标签页切换会话再回来，只要缓存仍在就可直接重听。
- 已生成的音频仅存在当前聊天页的内存里，最多保留 32 段、合计 48 MiB。达到上限时先释放最久没有播放的音频。删除会话会清除它的音频，刷新或关闭标签页会清空整页缓存。其他聊天标签页各自维护缓存。浏览器会记住朗读偏好。

### 用量与账户

聊天侧栏的「用量与账户」和顶部的「剩余提问」都会**新开标签页**，正在生成的回复可以继续。用量页显示「回到原对话」时，点击会聚焦来源聊天页并尝试关闭用量页。如果直接打开用量页，或原聊天页已关闭，「打开对话」会在当前标签页进入聊天。

每次打开或刷新用量页，代理都会用本次请求对应的账户并行查询官方的配额接口与本人资料接口。各栏目的数据如下。

| 栏目 | 展示内容 |
| --- | --- |
| 配额概览与限制 | 本周期总额、已用、剩余、使用进度，超限与封禁状态，以及上游返回的封禁剩余时间。 |
| 今日活动 | 当日提问、语音识别、语音合成次数。优先显示账户资料，缺项时取本次配额响应。 |
| 账户资料 | 对照两个来源的昵称、角色、会员状态、创建时间、语言、界面模式、长辈字号和外观偏好等。上游缺项时标为缺失，实际的零次数保留为零。 |
| 运行状态与诊断 | 本次查询时间、当前代理配置的监听地址和端口、正在运行的应用版本、凭证是否配置，以及筛选后的配额诊断信息。 |

配额查询失败时页面会说明状态未知。账户资料单独失败时，已查到的配额仍可查看。页面可切换中英文。聊天和用量页共用「跟随系统」（初始默认）、浅色、深色三档外观。更改后，同源的已开标签页同步更新。系统启用「减少动态效果」时，页面会减少过渡动画。

## 连接自己的客户端

在 Chatbox、Cherry Studio、NextChat 或 LobeChat 中，选择自定义 OpenAI 兼容提供方，在自定义模型列表中添加要用的模型 ID。One API / New API 等网关也可按同样方式配置上游渠道。以下示例假设客户端与代理在同一台电脑上。客户端后端运行在服务器或容器中时，`127.0.0.1` 指向该后端自身，需要填写从那里可访问的代理地址。

| 设置 | 值 |
| --- | --- |
| Base URL | `http://127.0.0.1:8088/v1`。客户端若自行附加 `/v1`，则填写 `http://127.0.0.1:8088`。 |
| API Key | 默认本机模式可填占位值 `sk-no-key-needed`。配置了 `PROXY_API_KEY` 时，填写实际代理密钥。 |
| 对话模型 | `fanzha-ai`、`fanzha-ai-deep`、`fanzha-ai-en`、`fanzha-ai-en-deep`。`gpt-4o-mini` 为中文标准模式的兼容别名。 |

如果 Chatbox 等客户端把对话命名为「您的提问超出了我的回答范畴」，请在客户端关闭「自动生成对话标题」或「总结标题」。这些功能会在后台另发一条通用命名指令，例如 `Generate a short title`。上游可能拒答这条指令，也可能为它计入一次提问。

### 模型名称怎么选

| 用途 | 中文 | 英文 |
| --- | --- | --- |
| 日常反诈问答，一次请求 | `fanzha-ai` | `fanzha-ai-en` |
| 深度研判，同一会话先取简版再展开 | `fanzha-ai-deep` | `fanzha-ai-en-deep` |

`gpt-4o-mini` 映射至中文标准问答。语音合成使用 `tts-1` 或 `tts-1-hd`，两者共用引擎。语音识别使用 `whisper-1`。这些兼容名称的请求都由反诈上游处理。客户端可用 `GET /v1/models` 获取完整列表，填写未知模型 ID 会收到 `400`。

### 怎样描述想核实的事

上游主要回答涉诈咨询，对于写通用代码、闲聊等请求，可能提示「您的提问超出了我的回答范畴」。描述真实遇到的情形时，可以说清对方自称是谁、要求你做什么、哪一步让你犹豫。下面是三种可以直接提问的场景。

- 「有人自称是我的领导，让我先垫付一笔钱。我能通过哪些独立渠道向领导核实？」
- 「一份兼职要求我运行所谓结算流水的脚本。我还没运行，怎样判断它会不会读取我的隐私？」
- 「对方自称办案人员，让我保密并转钱到‘安全账户’。我该怎样结束联系、保留证据？」

## HTTP 接口

以下路径均相对于启动地址。历史接口中的 `{handle}` 使用列表为当前账户返回的 `id`。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/`、`/health` | 浏览器访问 `/` 时跳转聊天页。脚本访问 `/` 可获得与 `/health` 相同的进程存活 JSON。 |
| GET | `/chat` | 聊天网页。 |
| GET | `/chat/history?page=1` | 从第 1 页开始读取当前账户的会话。每页最多请求 20 条，返回 `scope`、`items` 和 `next_page`。始终跟随 `next_page`，直到值为 `null`。每条含 `id`、`title`、`updated_at`。 |
| GET | `/chat/history/{handle}` | 返回 `scope` 和按时间顺序排列的 `messages`。每条含 `id`、`role`、`content`，同时具有简版和详细回答时保留 `detail`。同一账户的列表和详情共享 `scope`。请将 `id` 视为不透明值，切换账户或重启代理后重新读取列表。 |
| DELETE | `/chat/history/{handle}` | 用于确认删除一条账户记录，请求须带 `X-History-Action: delete`。使用当前账户在官方列表核对删除结果。批量操作逐条处理。 |
| GET | `/usage`、`/v1/dashboard/billing/usage` | 浏览器请求 HTML 时查询实时配额与账户资料。显式请求 `Accept: application/json` 时只查询并返回上游配额 JSON。计数单位为提问次数。 |
| GET | `/v1/models`、`/models` | 当前支持的模型 ID。 |
| POST | `/chat/session/completions` | 网页问答。首次发送时 `conversation` 可为空，续问时填写会话标识。`messages` 只传本轮用户问题，响应头 `X-Conversation-Handle` 返回可继续使用的标识。 |
| POST | `/v1/chat/completions`、`/chat/completions` | 标准和深度问答，支持普通 JSON 及 SSE 流。 |
| POST | `/v1/audio/speech` | 文本合成为 WAV，模型名为 `tts-1` 或 `tts-1-hd`，两者采用同一引擎。 |
| POST | `/v1/audio/transcriptions` | 上传音频并转为文字，模型名为 `whisper-1`。 |

查看本机模型和配额可以直接运行下列命令。模型列表由代理提供，第二条会实时查询上游。配额兼容路径 `/v1/dashboard/billing/usage` 返回的也是提问次数。

```bash
curl --fail http://127.0.0.1:8088/v1/models
curl --fail -H 'Accept: application/json' http://127.0.0.1:8088/usage
```

### 直接调用对话接口

下列 cURL 示例使用 Bash 语法。Windows 可用 Git Bash 或 WSL。默认本机模式可直接运行。设置了代理密钥时，给请求增加 `Authorization: Bearer <代理密钥>` 头。

```bash
curl -N http://127.0.0.1:8088/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"fanzha-ai","messages":[{"role":"user","content":"收到一条要求转账核验账户的短信，该怎样核实？"}],"stream":true}'
```

使用 Python SDK 时在客户端环境运行 `python -m pip install openai`，配置相同的本地地址即可。该 SDK 属于可选客户端依赖。

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8088/v1", api_key="sk-no-key-needed")
reply = client.chat.completions.create(
    model="fanzha-ai",
    messages=[{"role": "user", "content": "如何核实陌生来电的身份？"}],
)
print(reply.choices[0].message.content)
```

若要在终端逐段显示详细回答，可用同一个 `client` 将上面创建 `reply` 的部分替换为下例。这个例子会使用深度模式的两次提问额度。

```python
with client.chat.completions.create(
    model="fanzha-ai-deep",
    messages=[{"role": "user", "content": "有人冒充领导让我先垫款，怎样核实？"}],
    stream=True,
) as stream:
    for chunk in stream:
        for choice in chunk.choices:
            print(choice.delta.content or "", end="", flush=True)
print()
```

多轮请求应在 `messages` 中携带完整上下文。该兼容接口每次调用创建独立上游会话，`system`、`developer`、`user` 和 `assistant` 按角色和先后顺序编码为文本，角色区分依赖上游对这段文本的理解。用户消息的 `image_url` 内容块可传附件 URL，代理保留顺序并把 URL 交给上游，`detail` 仅接受 `auto`。实际识图能力和附件与上下文的关联取决于上游。

- `stream` 默认 `false`。流在已开始输出后发生错误时，会发送含 `error` 的 SSE 事件，再发送 `[DONE]`。客户端应检查事件内容。
- 正常的流式响应先发送助手角色，再发送 `delta.content` 增量，最后给出结束原因和 `[DONE]`。响应带有 `X-Accel-Buffering: no`。直连代理时逐段输出、经过网关后却整段出现，可先检查网关是否缓冲 `text/event-stream`。
- 代理默认接受上游输出正文后正常关闭连接，也识别 `[DONE]` 和上游答案事件中有效的 `exec_elapsed_secs`。若仅收到正常 EOF，静默截断和自然结束可能无法区分。确认上游稳定提供结束标记后，才适合启用 `UPSTREAM_REQUIRE_DONE`。
- `temperature` 支持 0 至 2，默认 0.1。`max_tokens` 和 `max_completion_tokens` 接受正整数，默认 2048，同时提供时须一致。`n` 支持 1。
- 上游未提供可靠的 token 统计。普通响应省略 `usage`，流式请求设置 `stream_options.include_usage=true` 时返回 `usage: null`。工具调用、结构化输出、多候选等未实现的能力会返回 `400`。

### 调用原有语音接口

先合成一段普通话音频，再将文件发回识别接口，可在同一个客户端检查两项功能。

```bash
curl --fail http://127.0.0.1:8088/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"tts-1","input":"请核实来电身份。","voice":"mandarin","response_format":"wav"}' \
  --output sample.wav

curl --fail http://127.0.0.1:8088/v1/audio/transcriptions \
  -F 'model=whisper-1' -F 'file=@sample.wav' -F 'response_format=json'
```

- **合成**支持 `mandarin`、`shanghainese`、`dongbei`、`guangxi`、`chongqing`、`english`，默认普通话。兼容音色名 `alloy`、`echo`、`fable`、`onyx`、`nova`、`shimmer` 统一映射为普通话。输出格式为 WAV，语速为 `1`。长文本优先按标点切分为最多 150 字符一段后拼接。网页内存缓存只用于该页重听，直接调用 HTTP 接口会发起合成。
- **识别**使用 `multipart/form-data`。`response_format=json` 返回 `{"text":"…"}`，`text` 返回纯文本。支持上传 WAV、WebM、MP3、M4A、MP4、Ogg、FLAC 等格式，实际解码取决于上游。单文件默认上限 25 MiB。`language`、`prompt` 和时间戳等参数当前返回 `400`。

想生成沪语可将上例的 `voice` 改为 `shanghainese`。使用会默认请求 MP3 的 SDK 时请显式指定 `response_format="wav"`。长文任一分段失败、WAV 数据损坏或分段的 PCM 参数不一致时，整次合成会报错。

## 配置与访问权限

复制[配置示例](.env.example)后填写实际值。服务从环境变量与项目 `.env` 读取配置。已有同名环境变量时以环境变量为准。将本人凭证仅保存在自己的受控环境中。

| 变量 | 默认值 | 作用 |
| --- | --- | --- |
| `FANZHA_BASE_URL` | `https://xzfzznt.gaj.sh.gov.cn` | 目标上游站点。 |
| `FANZHA_ACCESS_TOKEN`、`FANZHA_REFRESH_TOKEN` | 空 | 服务端使用的上游访问凭证，以及可选的续期凭证。 |
| `FANZHA_CHAT_KEY` | 空 | 可选上游聊天请求头 `X-Chat-Key`，只用于聊天。 |
| `DEFAULT_MODEL` | `fanzha-ai` | 请求未指定模型时使用的对话模型。 |
| `HOST`、`PORT` | `127.0.0.1`、`8088` | 服务监听地址和端口。 |
| `PROXY_API_KEY` | 空 | 代理本身的访问密钥。非回环监听须配置。 |
| `CORS_ORIGINS` | 空 | 额外可信的完整浏览器源，多个用逗号分隔，不支持通配符。账户历史接口仍要求同源。 |
| `TRUST_ENV_PROXY` | `false` | 是否让上游 HTTP 客户端读取代理等环境设置。系统网络路由另由操作系统控制。 |
| `TOKEN_STATE_FILE` | 空 | 可选持久化轮换后的凭证，如 `.fanzha-token-state.json`。文件绑定初始凭证及上游地址。 |
| `MAX_REQUEST_BODY_BYTES` | `33554432`（32 MiB） | 整个请求体上限，包括 multipart 开销。 |
| `MAX_AUDIO_UPLOAD_BYTES` | `26214400`（25 MiB） | 单个待识别音频的上限。 |
| `MAX_UPSTREAM_RESPONSE_BYTES` | `8388608`（8 MiB） | 上游 JSON、聊天流及音频处理的大小限制。 |
| `MAX_CHAT_CHARS`、`MAX_TTS_CHARS` | `128000`、`20000` | 聊天上下文（含附件 URL）与单次朗读输入各自的字符数上限。 |
| `UPSTREAM_REQUIRE_DONE` | `false` | 启用后要求上游给出明确结束标记。默认兼容输出有效内容后正常结束的上游流。 |

**默认本机模式**要求连接来源和 Host 都是回环地址。调用方不带凭证或使用 `sk-` 开头的占位值时使用服务端账户。需要以另一个账户调用时可提供自己的 `X-Upstream-Token`。未启用代理密钥时，非 `sk-` 开头的 Bearer 值也按上游访问凭证处理。

**远程部署**需要设置非回环 `HOST` 和随机的 `PROXY_API_KEY`，通过 HTTPS 网关访问。在客户端用 `Authorization: Bearer <代理密钥>` 验证代理身份。`X-Upstream-Token` 可单独指定调用方的上游账户。启用代理密钥后，直接在地址栏打开 `/chat` 或 `/usage` 需要能补充鉴权头的访问方式，否则会返回 `401`。`/` 和 `/health` 仍公开。

例如，`HOST=0.0.0.0` 会监听本机所有 IPv4 地址，客户端应填写网关的实际 HTTPS 域名。独立网页客户端需要跨域调用普通 API 时，可设置 `CORS_ORIGINS=https://chat.example.com`。来源包括协议和端口。代理密钥只由本代理校验，应通过请求头发送，避免写入 URL。

**账户历史**单独限制访问范围。远程调用方除了代理鉴权，还必须显式提供自己的 `X-Upstream-Token`。浏览器只允许同源读取，另一端口的本机网页也属于不同源。后端用本次凭证向官方查询本人身份，仅接受为该账户列表签发的会话标识。历史响应带有 `Cache-Control: no-store`。

**续期与重启**请保持单进程运行。服务端凭证遇到可重试的 `401` 时，使用已配置的刷新凭证刷新并重试一次，并发请求共享刷新结果。已经输出的聊天流不会从头重放。默认只在内存中保留轮换结果。需要跨重启保存可配置 `TOKEN_STATE_FILE`。调用方显式提供的上游凭证由调用方续期。

同一组服务端凭证刷新失败后有 5 秒冷却期。状态文件通过原子替换保存，示例路径 `.fanzha-token-state.json` 已列入 Git 忽略规则。支持 POSIX 权限的系统会将文件权限设为 `0600`。在 Windows 上应选择仅本人能访问的目录，且与 `.env`、源码分开。多个 worker 或副本各有自己的锁，共用这组凭证时无法协调轮换。

## 常见问题

| 现象 | 可以检查 |
| --- | --- |
| `start.bat` 提示缺少 `.venv`，或缺少 `python-multipart` | 在项目根目录按快速开始创建 `.venv`，用该环境的 Python 安装 `requirements.txt`。 |
| 网页能打开、上游数据却加载失败 | `/health` 只检测代理存活。查看用量页的配额与资料来源状态，核对本人配置、上游网络可达性和返回的错误码。 |
| `The read operation timed out` 或频繁断流 | 先在同一网络确认官方站点可访问。使用系统 VPN 或 TUN 时，核对上游域名 `xzfzznt.gaj.sh.gov.cn` 实际走的线路。`TRUST_ENV_PROXY=false` 只影响 HTTP 客户端读取的环境设置。如果当前网络允许直连，可对比该域名直连时的结果。 |
| `401` / `403` | 先区分代理密钥、上游账户凭证和浏览器来源。远程历史读取还需要调用方自己的上游凭证。 |
| 已登录但聊天返回 `403` | `This browser origin is not allowed.` 表示代理拒绝浏览器来源，`Remote access requires PROXY_API_KEY.` 表示非回环访问缺少代理鉴权。`Upstream access was denied.` 来自上游。只在平台明确为本人提供并要求聊天密钥时填写 `FANZHA_CHAT_KEY`。单凭 `403` 无法判定是哪项上游权限被拒。 |
| 历史记录打不开或返回 `404` | 重新刷新账户历史列表。账号变更、代理重启或记录不可用时，旧会话标识可能失效。 |
| 删除提示记录仍存在或返回 `409` | 官方列表尚未确认移除。刷新账户历史，核对仍存在的记录后再决定是否重试。 |
| 麦克风按钮不可用或没有文字 | 检查浏览器站点麦克风权限和安全上下文，或上传已有音频测试。识别结果先进入草稿。 |
| 回复无法自动播放 | 浏览器可能要求用户先与页面交互。可点击该条回复的播放按钮，继续使用已经生成的声音。 |
| `400` / `413` | 查看错误中的 `message`、`param`。检查模型与参数、文件格式、上传字节数和文本长度。 |
| `429` / `502` / `504` | 分别表示上游限流、请求或响应异常、请求超时。收到 `Retry-After` 时按其提示等待。 |

## 项目结构与测试

| 文件或目录 | 职责 |
| --- | --- |
| `start.bat`、`main.py` | Windows 启动入口，应用生命周期、鉴权中间件与路由注册。 |
| `get_token.bat`、`get_token.py` | 本人账户的可选登录配置工具。 |
| `config.py`、`auth.py`、`errors.py` | 配置与限制、代理鉴权与上游凭证选择、统一错误响应。 |
| `client.py`、`adapter.py`、`utils.py` | 上游通信与续期、对话协议与 SSE、WAV 校验与拼接。 |
| `account_history.py`、`account_display.py` | 当前账户的官方会话目录与问答、允许展示的账户字段。 |
| `routers/` | 聊天补全、模型、音频、聊天网页与历史、配额和健康检查。 |
| `templates/chat.html`、`templates/chat*.js`、`templates/chat*.css` | 对话、账户历史的读取和管理、流式显示、录音、朗读与页面样式。 |
| `templates/dashboard.html`、`templates/dashboard.css`、`templates/workspace*` | 用量页、共用视觉样式以及跨页主题设置。 |
| `tests/`、`pytest.ini`、`.github/workflows/tests.yml` | 自动测试、测试配置和 GitHub Actions 版本矩阵。 |

在项目根目录使用同一个虚拟环境运行测试。

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

自动测试使用模拟的上游响应，覆盖鉴权、账户历史分页与隔离、删除确认、SSE、音频缓存、实时用量和浏览器交互。GitHub Actions 的 Python 矩阵为 3.9、3.12、3.14，其中 3.12 的任务安装 Playwright 并检查系统 Chrome。在本机运行完整浏览器交互测试需要 Chrome 或 Chromium。跨标签页、主题和欢迎语的交互测试还需在虚拟环境执行 `python -m pip install playwright`，这些用例也可使用已安装的 Edge。若本机缺少依赖，`python -m pytest -q -rs` 会列出相应的跳过原因。

`python test_chat.py` 是单独的实际调用自检。先启动代理，再从另一个终端运行它，脚本会依次检查 `/health`、`/v1/models` 和深度流式问答。最后一步会使用当前配置账户的额度，完整回答为两次上游提问。

## 项目说明

本项目是独立的反诈平台协议适配项目，与公安部、国家反诈中心或上海市公安局无官方隶属或商业合作关系。原作者将其用于网络协议研究、API 代理机制学习和个人验证，并提醒使用者勿利用政务服务商业牟利、恶意滥用或批量刷量。使用上游服务时请遵循平台的授权范围、服务规则及适用法律，包括《中华人民共和国网络安全法》和《中华人民共和国反电信网络诈骗法》，避免干扰政务系统的正常运行。项目代码的许可条款见 [GPL-3.0](LICENSE)，兼容性变更记录见[维护说明](docs/maintenance.md)。

感谢 [Ghostdehole](https://github.com/Ghostdehole) 的项目与上游协议适配工作，以及 [yizhipipihe](https://github.com/yizhipipihe) 对网页对话、深度模式、凭证配置和启动脚本的贡献。
