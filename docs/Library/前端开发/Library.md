# 1 Library

顶部搜索框输入关键词，Collection 和 Media type 各选一项。Include all tags、Exclude any tags 每次选择一个完整名称，可重复选择多项。点击条件移除单项，Clear all 清除筛选并保留排序。侧栏数字来自全库，标题显示实际匹配数。

## 1.1 结果区域

每页 12 条。Newest first 和 Oldest first 按创建时间排列。筛选或排序变化时回到第一页。输入时立即取消上一次请求，新关键词经过 250 毫秒延迟发起查询。Retry 以当前条件重新加载。

从 [Collections 卡片](Collections.md) 进入时，Library 保留关键词和排序，按卡片集合重新加载第一页。

## 1.2 下载

详情页 Download 使用当前登录令牌请求原文件，按素材文件名保存。下载期间按钮禁用，请求出错后显示提示并恢复按钮。浏览器用例逐字节核对 sample-34.txt，并验证匿名访问限制和异常重试。

下载保留文件响应的原始字节。浏览器用例也覆盖上传 JSON 文件后按原文件名、原字节下载。

Export all to CSV 携带登录令牌和当前条件，排除分页参数。下载期间按钮显示进度，接口异常显示提示。详见 [导出清单](../后端开发/导出清单.md)。

## 1.3 浏览器验证

在 [检索样本](../数据库/检索样本.md) 对应的服务启动后，使用本机 Chrome、Node.js 和 playwright-core 执行 [浏览器测试](../../../tests/library.cjs)。在仓库根目录执行以下命令。测试依赖仅用于驱动 Chrome，应用继续使用原生 JavaScript。

```bash
npm install --no-save --package-lock=false playwright-core@1.66.0
node tests/library.cjs http://127.0.0.1:8000
```

测试覆盖登录、组合筛选、同时间跨页、排序重置、第二页下载全量、冲突空集、快速输入、错误重试、集合入口和窄屏布局。

## 1.4 详情页编辑

详情页按标签 ID 移除标签。标签名称只用于显示。浏览器用例验证带点号的标签可移除，素材继续出现在集合结果及导出的 CSV 中。详见 [素材编辑](../后端开发/素材编辑.md)。

[项目概况](../项目概况.md)
