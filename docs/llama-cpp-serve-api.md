# llama.cpp serve 模式 API 使用文档

> 适用对象：通过 HF Model Manager 的 `llama serve` 模式，或直接运行 `llama serve` / `llama-server` 启动的 llama.cpp HTTP 服务。
>
> 上游依据：[ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) 的 `tools/server/README.md`、`server.cpp`、`server-context.cpp`、`server-task.cpp` 等源码，核对版本为 master `9bee005774b5366bc7c2c1202785b70b9169ec28`（2026-12-31）。llama.cpp 迭代较快，具体字段和启动参数请以实际使用的版本为准。

## 1. 基本约定

### 1.1 地址与鉴权

- 地址：`http://<host>:<port>`，默认示例为 `http://127.0.0.1:9931`；OpenAI 兼容接口的 `base_url` 为 `http://<host>:<port>/v1`。
- 鉴权：未设置 `--api-key` 时无需鉴权，OpenAI SDK 可填任意占位 key（如 `sk-no-key-required`）。
- 设置 `--api-key KEY` 后，除 `/health` 等公开端点外，请在请求头携带 `Authorization: Bearer KEY`。
- 错误统一为 JSON：`{"error":{"code":400,"message":"...","type":"invalid_request_error"}}`，HTTP 状态码与 `code` 对应。

### 1.2 本项目中的 service / router 模式（重要）

本项目的 `llama serve` 模式以如下命令启动（见 `src/hf_model_manager/core/inference/llama_cpp.py`）：

```text
llama serve -m <模型.gguf> [--mmproj <mmproj.gguf>] [--device <设备>] \
  --host 127.0.0.1 --port 9931 -c <上下文> -ngl <层数> [-t <线程>] [额外参数]
```

选择 CPU 设备时程序会传入 `--device none` 并自动使用 `-ngl 0`。

`llama serve -m` 会连接后台 router（不存在时自动启动），模型作为子进程运行，**属于 router/service 模式**。使用该地址调用 API 时需要注意：

1. **每个请求都要指定模型名**。即使只有一个模型，也不能省略；`llama serve` 未使用 `--alias` 时，模型名由模型文件/路径推导。
2. 获取模型名：`GET /models`（或 `/v1/models`），取 `data[0].id`；`status.value` 为 `loaded` 时表示已就绪，模型加载中可能仍可排队。
3. 请求中模型名的位置：
   - POST JSON 接口：放在 JSON 请求体的 `"model"` 字段；
   - GET 接口：放在查询参数 `?model=<模型名>`；
   - WebSocket 接口：放在查询参数 `?model=<模型名>`；
   - 缺少模型名返回 `400 model name is missing from the request`，模型名错误返回 `model '<名称>' not found`。
4. 建议在运行对话框「额外参数」中加 `--alias my-model` 固定模型名，之后所有示例用 `"model": "my-model"` 即可。
5. 若服务复用已有 router，host/port 以运行中的服务为准；程序会自动对齐地址。

**router 模式下的已知限制（本版本上游源码）：** 路由层转发 POST 请求时只保留 JSON body 与 headers，不保留 `multipart/form-data` 中的文件。因此：

- `/v1/audio/transcriptions` 的 `file` 上传在 router/service 模式下不会到达模型子进程，会报 `No input file found for transcription`；请改用单模型独立服务（直接运行 `llama-server -m <模型> ...`，不要经 `llama serve`），或改用 WebSocket 实时转写，或升级 llama.cpp 后验证。
- `/tts` 使用 multipart 上传 `speaker_ref` 同样受影响；在 service 模式下请改用 JSON + `speaker_ref_b64`。
- `/metrics` 需要启动参数 `--metrics`，并且 router 模式下必须带 `?model=<模型名>`。

### 1.3 流式响应

- OpenAI 兼容接口（`/v1/chat/completions`、`/v1/completions`、`/v1/responses`、`/v1/messages` 等）：请求体 `"stream": true`，返回 `text/event-stream`，每行 `data: {...}`，以 `data: [DONE]` 结束（Anthropic 风格为对应事件流）。
- 非 OpenAI 接口 `/completion`：`"stream": true` 时返回 SSE，每行 `data: {...}`。
- `/v1/audio/transcriptions`：`stream=true` 时返回 SSE 的 `transcript.text.delta` 与 `transcript.text.done` 事件。
- `/tts`：`stream: true` 时直接流式返回音频字节；`/v1/audio/speech` 使用 `"stream_format": "audio"`。
- WAV 流式响应的头部长度字段为 `0xFFFFFFFF`，播放器按 EOF 结束读取。

## 2. 通用端点

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health`、`/v1/health` | 健康检查，公开端点。就绪返回 `200 {"status":"ok"}`；加载中返回 `503 {"error":{"code":503,"message":"Loading model","type":"unavailable_error"}}` |
| GET | `/models`、`/v1/models` | 列出模型及能力；router 模式返回所有模型，单模型模式返回一个元素 |
| GET | `/props` | 读取模型属性、上下文、模板、`modalities`、`media_marker`、TTS 的 `voices` 等；router 模式用 `/props?model=<名称>` |
| GET | `/metrics` | Prometheus 指标，需 `--metrics`；router 模式加 `?model=` |
| GET | `/slots` | 查看 slot 处理状态；router 模式加 `?model=` |
| POST | `/slots/{id_slot}?action=save\|restore\|erase` | 保存/恢复/清空指定 slot 的 prompt cache；router 模式在 JSON body 中加 `model` |
| GET / POST | `/lora-adapters` | 查询或设置 LoRA 适配器（需启动时加载 LoRA） |
| POST | `/tokenize` | 文本转 token，返回 `{"tokens":[...]}` |
| POST | `/detokenize` | token 转文本，返回 `{"content":"..."}` |
| POST | `/apply-template` | 用模型对话模板渲染 `messages`，返回 `{"prompt":"..."}` |
| GET / DELETE | `/models`、`POST /models/load`、`POST /models/unload` | router 模式的模型管理，见第 8 节 |

### 2.1 健康检查与模型列表

```bash
curl http://127.0.0.1:9931/health

curl http://127.0.0.1:9931/v1/models
```

`/v1/models` 返回示例（router 模式额外带 `status`、`source`、`aliases` 等字段）：

```json
{
  "object": "list",
  "data": [
    {
      "id": "my-model",
      "object": "model",
      "owned_by": "llamacpp",
      "aliases": ["my-model"],
      "architecture": {
        "input_modalities": ["text", "image"],
        "output_modalities": ["text"]
      },
      "context_length": 8192,
      "status": {"value": "loaded", "args": []},
      "meta": {"n_ctx_train": 131072, "n_embd": 4096, "n_params": 8030261312}
    }
  ]
}
```

用 `architecture` 判断模型类型：

- `input_modalities`：总是包含 `text`，可能另有 `image`、`audio`、`video`；
- `output_modalities`：普通文本模型为 `["text"]`；TTS 模型包含 `"audio"`（纯 TTS 模型可能只有 `["audio"]`）；决策模型包含 `"decisions"`。

### 2.2 属性、能力与 token 工具

```bash
curl "http://127.0.0.1:9931/props?model=my-model"

curl http://127.0.0.1:9931/tokenize -H "Content-Type: application/json" -d '{"content":"你好，世界"}'

curl http://127.0.0.1:9931/detokenize -H "Content-Type: application/json" -d '{"tokens":[1,2,3]}'

curl http://127.0.0.1:9931/apply-template -H "Content-Type: application/json" -d '{
  "model": "my-model",
  "messages": [{"role": "user", "content": "你好"}]
}'
```

`/props` 常用字段：`default_generation_settings`、`total_slots`、`model_path`、`chat_template`、`chat_template_caps`（含 `reasoning_effort_levels` 等）、`modalities`、`media_marker`（多模态请求插入图片/音频/视频的占位符）、`build_info`、`is_sleeping`、`voices`（TTS 预置音色，仅部分模型提供）。

`/tokenize` 请求体：`content`（字符串）、`add_special`（默认 `false`）、`parse_special`（默认 `true`）、`with_pieces`（默认 `false`，为 `true` 时每个 token 带 `piece`）。

## 3. 文本生成（LLM）

普通 LLM、对话模型、工具调用模型都使用本节接口。视觉/音频/视频输入见第 5 节，请求仍走 `/v1/chat/completions`。

### 3.1 OpenAI 兼容对话：`POST /v1/chat/completions`

```bash
curl http://127.0.0.1:9931/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-no-key-required" \
  -d '{
    "model": "my-model",
    "messages": [
      {"role": "system", "content": "你是一个乐于助人的助手。"},
      {"role": "user", "content": "用三句话介绍 llama.cpp。"}
    ],
    "temperature": 0.7,
    "max_tokens": 256
  }'
```

Python（OpenAI SDK）：

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:9931/v1", api_key="sk-no-key-required")
resp = client.chat.completions.create(
    model="my-model",
    messages=[{"role": "user", "content": "用三句话介绍 llama.cpp。"}],
)
print(resp.choices[0].message.content)
```

流式：

```python
stream = client.chat.completions.create(
    model="my-model",
    messages=[{"role": "user", "content": "写一首关于秋天的诗"}],
    stream=True,
)
for chunk in stream:
    delta = chunk.choices[0].delta
    if delta.content:
        print(delta.content, end="", flush=True)
```

常用请求字段：

| 字段 | 说明 |
| --- | --- |
| `messages` | OpenAI 格式消息数组；多模态内容见第 5 节 |
| `temperature`、`top_p`、`top_k`、`min_p`、`seed` | 采样参数（llama.cpp 额外支持 `mirostat` 等扩展参数） |
| `max_tokens` | 最大生成 token 数 |
| `stream` | 是否 SSE 流式返回 |
| `stop` | 停止词/序列 |
| `tools`、`tool_choice`、`parallel_tool_calls` | 工具调用；需要 `--jinja` 与支持工具的对话模板（可能需 `--chat-template-file` 或 `--chat-template chatml`） |
| `response_format` | `{"type":"json_object"}` 或 `{"type":"json_schema","schema":{...}}`（也接受 OpenAI 包装形式 `json_schema`）；与 `tools` 不能同时使用 |
| `chat_template_kwargs` | 传给 Jinja 模板的参数，如 `{"enable_thinking": false}` |
| `reasoning_effort` | 值为 `none` 时关闭思考；其他值传给模板 |
| `reasoning_format` | `none` 时输出原始文本而不解析思考内容 |
| `reasoning_control` | 设为 `true` 后可在生成中调用 `/v1/chat/completions/control` 提前结束思考段 |
| `prompt_hints` | 布尔值，覆盖服务默认的提示增强行为 |
| `cache_prompt` | 是否复用 prompt cache（默认 true） |

响应除标准 `choices`、`usage` 外，包含 llama.cpp 扩展 `timings`：`prompt_n`、`cache_n`、`predicted_n`、`prompt_ms`、`predicted_ms`、`predicted_per_second` 等；上下文总 token 数为 `prompt_n + cache_n + predicted_n`。思考内容在 `message.reasoning_content`；流式思考在 `delta.reasoning_content`。

工具调用示例：

```python
tools = [{
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "查询指定城市的天气",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}]
resp = client.chat.completions.create(
    model="my-model",
    messages=[{"role": "user", "content": "北京今天天气如何？"}],
    tools=tools,
)
print(resp.choices[0].message.tool_calls)
```

结构化输出示例：

```json
{
  "model": "my-model",
  "messages": [{"role": "user", "content": "把「张三 2026-12-31」转成 JSON"}],
  "response_format": {
    "type": "json_schema",
    "schema": {
      "type": "object",
      "properties": {
        "name": {"type": "string"},
        "date": {"type": "string"}
      },
      "required": ["name", "date"]
    }
  }
}
```

### 3.2 原生补全：`POST /completion`（非 OpenAI 兼容）

适合直接控制 prompt、token、sampling 与 cache 的场景。

```bash
curl http://127.0.0.1:9931/completion \
  -H "Content-Type: application/json" \
  -d '{
    "model": "my-model",
    "prompt": "Building a website can be done in 10 simple steps:",
    "n_predict": 128,
    "temperature": 0.8,
    "top_k": 40,
    "top_p": 0.95,
    "stream": false
  }'
```

- `prompt` 可为：字符串；token 数组 `[12, 34, 56]`；token 与字符串混合 `[12, "text", 56]`；对象 `{"prompt_string":"...","multimodal_data":["<base64>", ...]}`；以及上述元素组成的多 prompt 数组（响应为数组）。
- 多 prompt 中每个 prompt 可含一个 `multimodal_data` 数组，按 prompt 中 `media_marker` 的数量与顺序放置 base64 文件。
- 常用参数：`n_predict`（`-1` 不限制）、`temperature`、`top_k`、`top_p`、`min_p`、`dynatemp_range`、`seed`、`stop`、`n_keep`、`n_cmpl`、`n_probs`、`cache_prompt`、`grammar`、`json_schema`、`return_tokens`、`stream` 等。
- 响应字段：`content`、`tokens`、`stop`、`stop_type`、`stopping_word`、`generation_settings`、`model`、`prompt`、`timings`、`tokens_cached`、`tokens_evaluated`、`truncated` 等；`stream: true` 时返回 SSE，每个 `data` 为增量结果。

### 3.3 OpenAI 兼容补全：`POST /v1/completions`

```bash
curl http://127.0.0.1:9931/v1/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"my-model","prompt":"1, 2, 3,","max_tokens":16,"temperature":0}'
```

支持 OpenAI Completions 常用字段（`stream`、`stop`、`logprobs` 等），以及 llama.cpp 的 `mirostat` 等扩展参数。

### 3.4 代码填充：`POST /infill`

```bash
curl http://127.0.0.1:9931/infill \
  -H "Content-Type: application/json" \
  -d '{
    "model": "my-model",
    "input_prefix": "def add(a, b):\n    ",
    "input_suffix": "\n    return result",
    "n_predict": 64
  }'
```

请求字段：`input_prefix`、`input_suffix`、可选的 `input_extra`（`[{"filename":"...","text":"..."}]`）与 `prompt`；同时接受 `/completion` 的生成参数。用于 FIM（fill-in-the-middle）代码补全，需要模型本身支持 FIM。

### 3.5 其他兼容接口

| 接口 | 说明 |
| --- | --- |
| `POST /v1/responses` | OpenAI Responses API 兼容，内部转换为 chat completions；可通过 `extra_params` 传 llama.cpp 参数（如 `seed`、`min_p`、`repeat_penalty`） |
| `POST /v1/messages` | Anthropic Messages API 兼容；字段 `model`、`messages`、`max_tokens`（默认 4096）、`system`、`temperature`（默认 1）、`top_p`、`top_k`、`stop_sequences`、`stream`、`tools`（需 `--jinja`）、`tool_choice`、`extra_params` |
| `POST /v1/chat/completions/input_tokens` | 估算 chat 请求的输入 token 数，返回 `{"object":"response.input_tokens","input_tokens":N}` |
| `POST /v1/responses/input_tokens` | 同上，用于 Responses 请求 |
| `POST /v1/messages/count_tokens` | 同上，用于 Anthropic Messages 请求，返回 `{"input_tokens":N}` |
| `POST /v1/chat/completions/control` | 正在生成的请求控制；请求体 `{"model":"my-model","id":"<chatcmpl-id>","action":"reasoning_end"}`，原始请求需 `reasoning_control: true`；返回 `{"success":true}` 或带 `message` |

OpenAI Responses 示例：

```bash
curl http://127.0.0.1:9931/v1/responses \
  -H "Content-Type: application/json" \
  -d '{"model":"my-model","input":"用一句话解释量子纠缠"}'
```

Anthropic Messages 示例：

```bash
curl http://127.0.0.1:9931/v1/messages \
  -H "Content-Type: application/json" \
  -d '{
    "model": "my-model",
    "max_tokens": 256,
    "messages": [{"role": "user", "content": "你好"}]
  }'
```

## 4. 向量与重排模型

这类模型使用同一套 HTTP 服务，但启动参数不同（独立 `llama-server` 示例；通过 `llama serve` 启动时把 `--embedding` / `--pooling` 等放入「额外参数」）：

```bash
# 向量模型
llama-server -m embedding-model.gguf --embedding --pooling mean --host 127.0.0.1 --port 9931

# 重排模型（交叉编码器；二选一）
llama-server -m bge-reranker-v2-m3.gguf --embedding --pooling rank --host 127.0.0.1 --port 9931
llama-server -m bge-reranker-v2-m3.gguf --reranking --host 127.0.0.1 --port 9931
```

### 4.1 `POST /v1/embeddings`（OpenAI 兼容）

```bash
curl http://127.0.0.1:9931/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{"model":"my-model","input":["hello","world"],"encoding_format":"float"}'
```

```python
resp = client.embeddings.create(model="my-model", input=["hello", "world"])
print(resp.data[0].embedding[:4])
```

- 要求 pooling 不是 `none`；返回向量默认做 L2 归一化。
- `input` 可为字符串、字符串数组，或多模态内容对象数组（需 `--mmproj`）：每个元素形如 `{"content":[{"type":"text","text":"..."},{"type":"image_url","image_url":{"url":"..."}}]}`，也支持 `input_audio`、`input_video` 类型的 part；每个对象输出一个向量。
- 响应为 OpenAI 格式：`{"object":"list","data":[{"object":"embedding","index":0,"embedding":[...]}],"model":"...","usage":{"prompt_tokens":...,"total_tokens":...}}`。

### 4.2 `POST /embeddings` 与 `POST /embedding`（非 OpenAI 兼容）

- `POST /embeddings`：支持所有 pooling；`--pooling none` 时返回每个 token 的未归一化向量。请求体 `{"content":"..."}`（也支持多模态），响应为数组：`[{"index":0,"embedding":[...]}]`。
- `POST /embedding`：旧式接口，请求体 `{"content":"...","embd_normalize":2}`。`embd_normalize` 取值：`-1` 不归一化、`0` 最大绝对值、`1` Taxicab、`2` L2，`>2` 为 P-Norm；可选 `pool_groups`（按 token 区间分组池化，需 `--pooling mean/cls/last`）与 `pool_unit`（`token` 或 `byte`）。

### 4.3 `POST /rerank`（别名 `/reranking`、`/v1/rerank`、`/v1/reranking`）

按请求体中携带文档的字段自动决定返回格式：

- `query` + `texts` → **TEI 格式**，返回裸数组 `[{"index":0,"score":0.98}, ...]`；可加 `return_text: true` 回显文档文本。
- `query` + `documents` → **Jina 格式**，返回 `{"model":"...","object":"list","usage":{...},"results":[{"index":0,"relevance_score":0.98}, ...]}`，支持多模态对象 `{"text":"...","image":"https://... 或 data URI 或 base64"}`。

```bash
curl http://127.0.0.1:9931/v1/rerank \
  -H "Content-Type: application/json" \
  -d '{
    "model": "my-model",
    "query": "什么是机器学习？",
    "texts": [
      "机器学习是人工智能的一个分支。",
      "蟒蛇是一种大型蛇类。"
    ],
    "top_n": 2
  }'
```

结果按分数降序、按 `top_n` 截断，分数为 `[0, 1]` 的相关概率；`model` 字段在 Jina 响应中原样回显。双向编码器重排模型必须把整段输入放入 `--ubatch-size`，输入过长时请调大该参数。

## 5. 多模态输入（视觉 / 音频 / 视频）

将模型的 `--mmproj` 指向多模态投影文件，并通过 `/v1/models` 的 `architecture.input_modalities` 或 `/props` 的 `modalities` 确认能力。常见模型：Gemma 3/4、Qwen2.5-VL / Qwen3-VL（图像）、Qwen2.5-Omni / Qwen3-Omni（图像+音频+视频）、Voxtral、Qwen3-ASR、LFM3-Omni（含视频音轨）等。

### 5.1 Chat Completions 的 content parts

`messages[i].content` 使用数组：

| type | 字段 | 说明 |
| --- | --- | --- |
| `text` | `text` | 普通文本 |
| `image_url` | `image_url.url` | 远程 URL、base64、`data:image/...;base64,...` 或本地文件 `file://...`；支持 jpeg/png/gif/bmp/tga/pnm，webp 需要 PATH 中有 ffmpeg |
| `input_audio` | `input_audio.data` 或 `input_audio.url` | 远程 URL、base64 或本地文件；支持 miniaudio 可解码的 mp3/wav/flac 等，`format` 字段被忽略，格式自动识别 |
| `input_video` | `input_video.data` 或 `input_video.url` | 远程 URL、base64 或本地文件；格式取决于 ffmpeg 构建；支持视觉+音频的模型（LFM3-Omni）会同时读取视频音轨 |

本地文件必须使用 `file://` 前缀，且服务端启动时需设置 `--media-path <目录>`（允许访问的目录）；否则请改用 data URI/base64。

```python
import base64
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:9931/v1", api_key="sk-no-key-required")
b64 = base64.b64encode(open("photo.png", "rb").read()).decode()
resp = client.chat.completions.create(
    model="my-model",
    messages=[{
        "role": "user",
        "content": [
            {"type": "text", "text": "描述这张图片。"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ],
    }],
)
print(resp.choices[0].message.content)
```

音频输入示例（base64）：

```python
audio_b64 = base64.b64encode(open("speech.wav", "rb").read()).decode()
resp = client.chat.completions.create(
    model="my-model",
    messages=[{
        "role": "user",
        "content": [
            {"type": "input_audio", "input_audio": {"data": audio_b64}},
            {"type": "text", "text": "转写这段音频并总结内容。"},
        ],
    }],
)
```

### 5.2 原生 `/completion` 的多模态输入

`/completion` 和 `/embedding` 通过 `prompt` 对象中的 `multimodal_data` 传文件，每个 base64 文件对应 `prompt_string` 中一个 `media_marker`（来自 `/props` 或 `/apply-template` 的结果）：

```json
{
  "model": "my-model",
  "prompt": {
    "prompt_string": "<__media_xxxx__>请描述这张图片",
    "multimodal_data": ["<base64>"]
  },
  "n_predict": 128
}
```

## 6. 语音合成（TTS）

### 6.1 启动与能力

通过 HTTP 提供 TTS 时，运行的是 **server 模式 + TTS 模型**，不是本项目的 `llama-tts` 一次性合成模式（后者直接输出 WAV 文件，不提供 HTTP API）。

```bash
# 示例：独立 llama-server 启动 TTS 模型（多数 TTS 模型需要配套 mmproj）
llama-server -m tts-model.gguf --mmproj mmproj-tts.gguf --host 127.0.0.1 --port 9931
```

在本项目中：运行对话框选择引擎 `llama.cpp`、模式 `llama serve`，模型选 TTS 的 GGUF，多模态投影选配套 mmproj，端口与地址按需设置；需要固定模型名时在「额外参数」加 `--alias my-model`。

支持的 TTS 模型类型（参考 `docs/multimodal/tts.md`）：Qwen3-TTS、Pocket TTS、Phonon、Soprano、LFM3-Audio、Chatterbox、Drama 3、ZONOS3、Fish Audio S2 Pro、YuE2（歌曲）、MiniMax Music 3（歌曲）、Hibiki（仅实时语音翻译）、Kokoro、tiny-voca、VoxCPM2、Reverb-TTS 等。各模型支持的参数不同（例如 `lang`、`voice`、`speed`、`speaker_ref`），不支持的非默认参数会返回 400。

先检查能力与预置音色：

```bash
curl "http://127.0.0.1:9931/models?model=my-model"
curl "http://127.0.0.1:9931/props?model=my-model"
```

`architecture.output_modalities` 包含 `"audio"` 表示可合成；`/props` 的 `voices` 列出预置音色（仅部分模型有）。启动时也可用 `--tts-voice`、`--tts-lang` 设置默认值。

### 6.2 `POST /tts`（llama.cpp 原生语音接口）

```bash
curl http://127.0.0.1:9931/tts \
  -H "Content-Type: application/json" \
  -d '{
    "model": "my-model",
    "input": "你好，这是一段语音合成测试。",
    "lang": "zh",
    "voice": "female",
    "response_format": "wav"
  }' -o output.wav
```

在 service/router 模式下使用 `speaker_ref_b64` 做音色克隆（不要用 multipart 文件上传）：

```bash
curl http://127.0.0.1:9931/tts \
  -H "Content-Type: application/json" \
  -d '{
    "model": "my-model",
    "input": "你好。",
    "lang": "zh",
    "speaker_ref_b64": "<参考音频 wav/mp3 的 base64>",
    "speaker_ref_text": "参考音频对应的文字",
    "response_format": "wav"
  }' -o cloned.wav
```

（单模型模式也可用 `multipart/form-data`：`-F "input=..." -F "speaker_ref=@speaker.wav;type=audio/wav"`；但 router 模式不转发文件，见 1.2。）

主要参数：

| 参数 | 说明 |
| --- | --- |
| `input`（别名 `prompt`） | 要合成文本，必填 |
| `lang` | 语言代码（模型相关，如 `en`、`zh`） |
| `raw_prompt` | 为 `true` 时跳过模型模板预处理（文本归一化、音素转换等），默认 `false` |
| `voice` | `/props` 中 `voices` 之一；与 `speaker_ref` / `speaker_ref_b64` 互斥；都不传时使用第一个预置音色 |
| `speaker_ref` | 参考音频文件，**仅 `multipart/form-data` 文件字段**（不是 JSON 字段）；用于音色克隆；模型无音色编码器时拒绝 |
| `speaker_ref_b64` | 参考音频 base64，用于音色克隆（JSON 或表单文本字段）；与 `speaker_ref` 同义，两者都传时以上传的文件为准；模型无音色编码器时拒绝 |
| `speaker_ref_text` | 参考音频文字，部分模型（Fish Audio S2 Pro、Qwen3-TTS 等）用于提升克隆相似度 |
| `top_k`、`top_p`、`temperature`、`repeat_penalty`（别名 `repetition_penalty`，默认 1.05）、`seed` | 采样参数；`seed=-1` 随机 |
| `speed` | 语速倍率，默认 1.0；仅部分模型支持，不支持时传非 1.0 会 400 |
| `loudness` | 目标响度 LUFS，默认 0.0；仅部分模型支持 |
| `cfg_scale`、`flow_steps` | 仅部分模型（YuE2、MiniMax Music 3）支持 |
| `n_predict` | 最大音频帧数，默认由模型决定（多数 512），通常在结束 token 处提前停止 |
| `response_format` | `wav`（默认）、`pcm`（float32 LE 裸样本，无头，多声道交错）、`pcm16`（有符号 16 位 LE 裸样本）；PCM 的 `Content-Type` 会带采样率/声道信息 |
| `stream` | `true` 时边生成边流式返回音频字节；WAV 头长度字段为 `0xFFFFFFFF` |

响应直接是音频字节，默认 `Content-Type: audio/wav`。`response_format=pcm16` 响应头类似 `audio/pcm;rate=24000;encoding=signed-int;bits=16`。

### 6.3 `POST /v1/audio/speech`（OpenAI 兼容语音接口）

请求会转换为 `/tts` 请求，因此 `/tts` 的扩展参数（如 `lang`、`seed`、`speaker_ref_b64`、`cfg_scale`、`flow_steps`）也可使用。

```bash
curl http://127.0.0.1:9931/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{"model":"my-model","input":"Hello, this is a test.","voice":"female","response_format":"wav"}' \
  -o speech.wav
```

```python
with client.audio.speech.with_streaming_response.create(
    model="my-model",
    voice="female",
    input="Hello, this is a test.",
    response_format="wav",
) as response:
    response.stream_to_file("speech.wav")
```

兼容性说明：

- `voice` 必须是 `/props` 的 `voices` 中的名称，或 `{"id": "..."}`；不映射 OpenAI 的 `alloy` 等名称。
- `response_format` 仅支持 `wav`（默认）与 `pcm`（有符号 16 位 LE 单声道裸样本）；不支持 `mp3`、`opus` 等。
- 输出采样率为模型采样率，不重采样到 OpenAI 的 24 kHz；`Content-Type` 会带实际采样率。
- `stream_format` 仅支持 `audio` 或省略；`sse` 会被拒绝。
- `instructions` 字段被忽略。

## 7. 语音识别（ASR / 转写）

### 7.1 模型与启动要求

需要支持音频输入的模型并加载对应 `--mmproj`（`/props` 或 `/v1/models` 显示 `audio` 输入能力）；典型模型包括 Qwen3-ASR、Voxtral Realtime、LFM3-Audio（live ASR）等。音频支持来自 `libmtmd`，常见输入格式为 wav/mp3/flac 等 miniaudio 可解码格式。

在本项目中同样通过 `llama serve` 运行，并在运行对话框选择配套 mmproj；用 `/v1/models` 确认 `input_modalities` 包含 `audio`。

### 7.2 离线转写：`POST /v1/audio/transcriptions`

> **注意**：截至本文核对的上游版本，service/router 模式（本项目 `llama serve` 的默认形态）不会把 multipart 的 `file` 转发到模型子进程，会返回 `No input file found for transcription`。离线转写请单独以 `llama-server -m <模型> --mmproj <音频投影> --host 127.0.0.1 --port 9931` 启动（单模型模式），或改用 7.3 的实时 WebSocket。

请求：`multipart/form-data`，字段 `file` 为音频文件（必填），其他字段为普通表单文本（也可在单模型模式下以 query 参数传递，但推荐表单）：

| 字段 | 说明 |
| --- | --- |
| `model` | 模型名；router/service 模式必填，单模型模式可省略（传了也接受） |
| `file` | 音频文件，必填；支持模型可解码的音频格式 |
| `language` | 语言代码（如 `zh`、`en`）；部分模型模板不使用该字段时会附加到提示中 |
| `prompt` | 提示文本（替换默认 ASR 指令/上下文） |
| `response_format` | 仅支持 `json`（默认）；其他值返回错误 |
| `stream` | `"true"` 时返回 SSE 增量事件 |
| `max_tokens` | 最大输出 token 数 |
| `temperature` | 采样温度 |

非流式示例：

```bash
curl http://127.0.0.1:9931/v1/audio/transcriptions \
  -F "model=my-model" \
  -F "file=@audio.wav" \
  -F "language=zh" \
  -F "response_format=json"
```

非流式响应：

```json
{
  "type": "transcript.text.done",
  "text": "转写出的完整文本",
  "usage": {
    "type": "tokens",
    "input_tokens": 120,
    "output_tokens": 18,
    "total_tokens": 138,
    "input_tokens_details": {"cached_tokens": 0}
  }
}
```

流式（`stream=true`）返回 SSE：

```text
data: {"type":"transcript.text.delta","delta":"你好"}

data: {"type":"transcript.text.delta","delta":"，世界"}

data: {"type":"transcript.text.done","text":"你好，世界","usage":{...}}
```

Python（OpenAI SDK；适用于单模型独立服务地址）：

```python
with open("audio.wav", "rb") as f:
    transcript = client.audio.transcriptions.create(
        model="my-model",
        file=f,
        language="zh",
        response_format="json",
    )
print(transcript.text)
```

### 7.3 实时转写与实时对话：WebSocket `/v1/realtime`

- 连接：`ws://127.0.0.1:9931/v1/realtime?intent=transcription&model=my-model`（service 模式必须带 `model`；单模型模式可省略）。
- 用于「边说边出字」的模型（如 Voxtral Realtime）或带 `asr` 模板的 live ASR 模型（如 LFM3-Audio）。不带 `?intent=transcription` 时是 OpenAI Realtime 风格的实时对话/语音翻译会话。
- 音频编码：PCM16 单声道；默认采样率以 `session.created` 里的 `audio.input.format.rate` 为准，可用 `session.update` 设置 8000–192000 Hz（服务端会重采样）。
- 典型客户端事件：

```json
{"type":"session.update","session":{"instructions":"请转写用户语音。","input_audio_transcription":{"language":"zh"}}}
{"type":"input_audio_buffer.append","audio":"<base64 PCM16>"}
{"type":"input_audio_buffer.commit","final":true}
```

- 服务端事件：`input_audio_buffer.committed`、`conversation.item.input_audio_transcription.delta`（`delta` 为新增文本）、`conversation.item.input_audio_transcription.completed`（`transcript` 为完整文本）、`response.output_text.delta` / `response.output_audio.delta`（对话模式）、`error` 等。
- `input_audio_buffer.commit` 可用 `final: true` 结束输入；关闭连接也会结束会话。
- live ASR 在停顿约 15 秒时重启上下文，最长约 30 秒后重启，转写文本会换行继续；`commit` 会补静音以触发剩余文本。
- 全双工模型 Hibiki 为语音翻译场景，无显式轮次，约 80 ms 输入产生约 80 ms 输出，支持约 120 秒窗口。

最小 Python 示例（`websockets` 库）：

```python
import asyncio, base64, json, wave
import websockets

async def main():
    uri = "ws://127.0.0.1:9931/v1/realtime?intent=transcription&model=my-model"
    async with websockets.connect(uri) as ws:
        print(await ws.recv())  # session.created
        await ws.send(json.dumps({"type": "session.update", "session": {
            "input_audio_transcription": {"language": "zh"}}}))
        wav = wave.open("audio_16k.wav", "rb")  # 需为 PCM16
        frames = wav.readframes(wav.getnframes())
        for i in range(0, len(frames), 6400):  # 每 0.2 秒发送一次（16kHz）
            await ws.send(json.dumps({
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(frames[i:i+6400]).decode()}))
            await asyncio.sleep(0.2)
        await ws.send(json.dumps({"type": "input_audio_buffer.commit", "final": True}))
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("type", "").endswith(".completed"):
                print(msg.get("transcript") or msg)
                break

asyncio.run(main())
```

（实际使用请确保音频为 PCM16、采样率与 `session.created` 报告的一致，或将音频重采样到会话设置的采样率。）

## 8. service / router 模型管理接口

service 模式（`llama serve` / `llama service`）的管理接口如下：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/models`、`/v1/models` | 列出所有模型（含 `status`、`architecture`、`context_length` 等） |
| POST | `/models/load` | 加载指定模型；请求体如 `{"model":"my-model"}`，可加 `"autoload": true` 等参数（具体以版本为准） |
| POST | `/models/unload` | 卸载指定模型；`?wait=1` 时等待子进程退出再返回 |
| DELETE | `/models?model=<名称>` | 仅删除缓存中的模型（`can_remove: true`）；可加 `sidecar=mmproj` 仅删除侧车文件 |
| GET | `/models/sse` | 订阅模型状态变化 SSE 事件 |
| POST | `/models` | 下载/新增模型（缓存或 preset 相关） |

这些接口的 JSON 请求体同样需要 `"model"` 指定目标模型；`llama serve` 启动的 router 若使用 `--no-models-autoload`，未加载模型不会自动启动，此时列表请求会返回错误，需要先 `POST /models/load` 或带 `?autoload=true`。

## 9. 模型类型与接口速查

| 模型类型 | 推荐接口 | 启动要点 |
| --- | --- | --- |
| 文本/对话/推理 LLM | `POST /v1/chat/completions`、`POST /completion` | 普通 `llama serve -m`；工具调用需 `--jinja` |
| 代码补全模型 | `POST /infill`、`POST /v1/completions` | 模型需支持 FIM |
| 视觉/音频/视频理解模型 | `POST /v1/chat/completions`（content parts） | 需 `--mmproj`；本地文件加 `--media-path` |
| 向量模型 | `POST /v1/embeddings`、`/embeddings`、`/embedding` | `--embedding --pooling <mean/cls/last/none>` |
| 重排模型 | `POST /rerank`（Jina/TEI 格式） | `--embedding --pooling rank` 或 `--reranking` |
| TTS 语音合成模型 | `POST /tts`、`POST /v1/audio/speech` | server 模式 + TTS 模型 + 配套 mmproj；音色用 `/props voices` |
| ASR 离线转写模型 | `POST /v1/audio/transcriptions` | 需音频 mmproj；service 模式受 multipart 限制，建议独立 `llama-server` |
| 实时 ASR / 语音对话/翻译 | WebSocket `/v1/realtime` | 需音频模型；`intent=transcription` 用于转写 |
| 决策模型 | `POST /v1/systemone` | 输出模态含 `decisions`，TypeSafe 兼容接口 |
| OpenAI Responses 客户端 | `POST /v1/responses` | 兼容转换到 chat completions |
| Anthropic Claude 客户端 | `POST /v1/messages` | 兼容 Messages API；工具需 `--jinja` |

## 10. 常见错误与排查

| 现象 | 原因与处理 |
| --- | --- |
| `400 model name is missing from the request` | service/router 模式未传模型名：POST 放在 JSON `model`，GET/WS 放在 `?model=` |
| `model '<名称>' not found` | 名称与 `/models` 不一致；用 `/v1/models` 的 `id`，或启动时加 `--alias` |
| `503 Loading model` / `unavailable_error` | 模型仍在加载；轮询 `/health` 或 `/models` 的 `status.value` 直到 `loaded` |
| `The current model does not support audio input.` | 模型未加载音频 `--mmproj`，或模型本身不支持音频输入 |
| `No input file found for transcription` | router 模式丢失了 multipart 文件；改用单模型 `llama-server` 或实时 WS（见 7.2 节） |
| 工具调用不生效或报模板错误 | 确认启动参数包含 `--jinja`，并检查模型模板；必要时 `--chat-template-file` 指定工具兼容模板 |
| TTS 返回 400（speed/loudness/cfg_scale 等） | 当前 TTS 模型不支持该参数；保持默认值或不传 |
| 输出音频播放异常/时长错误 | 流式 WAV 头长度为 `0xFFFFFFFF`，使用支持读到 EOF 的播放器；PCM 模式需按响应头采样率/位深自行封装 |
| 重排报输入过长 | 增大 `--ubatch-size` 以容纳整段 query + document |
| 生成被截断或上下文不足 | 检查 `--ctx-size`（`-c`）与 `n_predict`；使用 `/v1/chat/completions/input_tokens` 或 `/tokenize` 预估输入 token |
| 请求返回 401/403 | 服务设置了 `--api-key`，请求需带 `Authorization: Bearer <key>` |

## 11. 参考

- llama.cpp 服务端文档：<https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md>
- TTS 模型与参数说明：<https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal/tts.md>
- 多模态说明：<https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md>
- OpenAI API 参考：<https://platform.openai.com/docs/api-reference>
- Anthropic Messages API：<https://docs.anthropic.com/en/api/messages>
- 本项目推理实现：`src/hf_model_manager/core/inference/llama_cpp.py`
