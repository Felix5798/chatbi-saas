# ChatBI（FastAPI）

## 启动

在项目根目录 `d:\DevelopProject\chatbi`：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r .\requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

兼容：`uvicorn api.testapi:app`（与 `main:app` 相同）。

## 接口说明

- `GET /health`：存活检查  
- `POST /chatbi/run`：整轮跑完后一次性返回 JSON（非流式）  
- `POST /chatbi/stream`：**SSE 流式**，body `{"query":"..."}`，`text/event-stream`  
- `GET /chatbi/stream?query=...`：同上，便于浏览器 `EventSource`  

阶段日志在服务端进程里以 **logging INFO** 输出（见 `graph.chatbi_stream`）。

## 示例客户端（推荐流式）

```powershell
python .\examples\call_chatbi_api_demo.py
python .\examples\call_chatbi_api_demo.py "你的问题"
python .\examples\call_chatbi_api_demo.py --sync "你的问题"
```

```powershell
curl -N -X POST http://127.0.0.1:8000/chatbi/stream -H "Content-Type: application/json" -d "{\"query\":\"你好\"}"
```

Swagger：`http://127.0.0.1:8000/docs`
