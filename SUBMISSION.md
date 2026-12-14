# 1 素材检索与结果导出

Library 支持组合筛选、稳定分页和 CSV 全量导出。港口活动样本匹配 27 张图片，三页分别显示 12、12、3 张。在第二页下载的清单包含全部 27 条记录，UUID 顺序与列表一致。

## 1.1 运行

在仓库根目录执行以下命令。示例使用 Bash、Python 3.12 和独立的空数据目录。

```bash
uv venv --python 3.12
uv pip install -e '.[dev]'
export KEEPSTACK_AI_ENABLED=false KEEPSTACK_OCR_ENABLED=false
export KEEPSTACK_DATA_DIR=./data/harbor
uv run --no-sync python -m tests.seed_search
uv run --no-sync python -m keepstack
```

PowerShell 使用 `$env:KEEPSTACK_AI_ENABLED='false'`、`$env:KEEPSTACK_OCR_ENABLED='false'`、`$env:KEEPSTACK_DATA_DIR='./data/harbor'` 设置相同选项。生成命令只执行一次。再次启动时使用同一目录，直接运行最后一条命令。

访问 [本地页面](http://localhost:8000)，使用 README 中的演示账号登录。输入 `harbor`，选择 Harbor Campaign 和 image，在 Include all tags 依次选择 approved、campaign，在 Exclude any tags 选择 internal。切到第二页点击 Export all to CSV。再将 approved 加入排除条件，预期匹配 0 条，下载文件只含表头。

## 1.2 实测结果

在仓库根目录运行 `uv run --no-sync python -m pytest -q -rs`。[接口测试](tests/test_search.py) 自动生成独立数据，样本生成器见 [seed_search.py](tests/seed_search.py)。浏览器用例按 [Library 验证步骤](docs/Library/前端开发/Library.md) 运行。

| 验证项 | Windows、Python 3.12.12、SQLite 3.50.4 |
| --- | --- |
| pytest | 46 项通过，2 项跳过，其中本题 24 项全部通过 |
| 分页和导出 | 升降序各核对 27 个 UUID，同一创建时间跨页无重复或遗漏 |
| 大字段和多批次 | 默认列表返回 60 条，CSV 完整导出 65 条，65,536 字符的中文描述逐字一致 |
| 编辑 | 修改标题、描述，添加或删除标签后，关键词、标签筛选和 CSV 同步反映修改 |
| 编辑提交和标签删除 | 保存期间读取旧标题，事务提交后查询和 CSV 读取新标题。移除点号标签后，素材继续出现在集合结果和 CSV 中 |
| 列表契约及集合入口 | 非 active 状态、语义检索不支持的组合均返回 HTTP 422。Harbor Campaign 卡片显示 33 条活跃素材，带 harbor 关键词进入时匹配 32 条 |
| 详情页原文件下载 | 登录下载返回 HTTP 200，`sample-34.txt` 和 `reviewmanifest.json` 的文件名及字节内容一致。匿名请求返回 HTTP 401，模拟 HTTP 500 后重试成功 |
| Chrome | 登录、快速切换、重置页码、下载、异常提示和重试通过，覆盖 1420 和 375 像素视口 |

## 1.3 实现取舍

- 关键词沿用原有 FTS5 字段及前缀分词。空白输入不限关键词，纯标点返回空集。标签按完整名称匹配，包含标签全部命中，排除标签命中任一项即排除。
- 列表、总数和导出共用筛选条件。创建时间相同按 ID 同向排序。偏移分页实现简单，深页查询会扫描更多记录。前端输入时立即取消旧请求。
- CSV 使用带 BOM 的 UTF-8 和标准 CSV 转义。tags 为按名称排序的 JSON 字符串数组，空标签为 `[]`。服务端分批发送 CSV。清单和详情页原文件下载共用带登录令牌的请求，浏览器接收完整文件后保存。应用沿用现有依赖，额外的 playwright-core 只用于可选浏览器测试。

## 1.4 限制及已知问题

- README 要求的功能均已完成。页面采用关键词搜索，跨请求的一致性以数据不变为前提。大文件下载时浏览器内存占用随文件大小增加。
- 本机缺少本地视觉模型和 Tesseract，pytest 跳过对应的两项上游测试。启动事件和测试客户端产生 3 条弃用警告。

[项目概况](docs/Library/项目概况.md)，[检索样本](docs/Library/数据库/检索样本.md)，[项目日志](docs/Library/项目日志.md)
