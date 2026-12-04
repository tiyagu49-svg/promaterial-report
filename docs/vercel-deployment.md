# Vercel 版部署

仓库现在可以同时承载两个入口：

- Streamlit 版：[`streamlit_app.py`](../streamlit_app.py)，继续部署在 Streamlit Community Cloud。
- Vercel 版：Next.js 首页和 `api/` 下的 Python Functions。

Vercel 版复用现有行情数据读取代码，提供只读行情接口和受限的行情问答接口。公网问答不运行项目里可写文件、执行 Python、删除文件或推送 Git 的通用多 Agent 工具，以免把本地自动化权限暴露给任意访客。Streamlit 版继续保留原有功能。

## 导入项目

1. 在 Vercel 选择 **Add New → Project**，导入 `tiyagu49-svg/promaterial-report` 仓库。
2. Root Directory 选仓库根目录 `multi-agent-platform`。
3. Framework Preset 选 Next.js；Install Command 使用 `npm install`，Build Command 使用 `npm run build`。
4. 在 Project Settings → Environment Variables 设置 `LLM_PROVIDER`、`LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。密钥只填 Vercel 环境变量，不放进 Git，也不复用 Streamlit Secrets 的存储位置。
5. 部署完成后确认首页、`/api/market` 和行情助手都能正常返回。

`LLM_BASE_URL` 和 `LLM_MODEL` 应填写你当前模型供应商提供的 OpenAI 兼容地址与模型名。AI 模型调用费用由模型供应商单独计费；Vercel 免费额度不包含模型 Token 费用。

## 免费额度说明

Vercel Hobby 标为 `$0/月`，但只面向个人或非商业使用，且函数运行时长、调用数、流量等有额度限制。当前部署给老板或公司正式业务使用前，需要核对 Vercel Hobby 条款是否适用；超出额度可能暂时无法继续使用功能。详见 [Vercel Hobby 计划](https://vercel.com/docs/plans/hobby) 和 [Vercel Python Functions 文档](https://vercel.com/docs/functions/runtimes/python)。

## 本地开发

先安装 Node.js 与 npm，然后在仓库根目录执行：

```bash
npm install
npm run dev
```

这会启动 Next.js 页面。要在本地同时运行 Python Functions，可安装 Vercel CLI 后执行 `vercel dev`，并在本地 `.env` 中设置上述模型变量。`.env` 已列入 `.gitignore`，不要提交密钥。

Vercel 的 Python 运行时按请求启动函数，不是常驻 Streamlit 服务器。行情接口设置了短时缓存；实时读取外部公开站点仍会受其可用性和 Vercel Hobby 函数时限影响。
