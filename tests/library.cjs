// 使用 tests.seed_search 生成的独立素材库和本机 Chrome。
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");

async function checkLibrary(page) {
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const waitFor = (id, text) => page.waitForFunction(
    ([id, text]) => document.getElementById(id).textContent === text, [id, text]
  );
  async function download() {
    const [file] = await Promise.all([
      page.waitForEvent("download"), page.click("#export-csv"),
    ]);
    return readFile(await file.path(), "utf8");
  }

  await page.goto(process.argv[2] || "http://localhost:8000");
  await page.click("#login-form button");
  await waitFor("result-title", "Library (34)");
  await page.fill("#search", "harbor");
  await page.selectOption("#collection", { label: "Harbor Campaign" });
  await page.selectOption("#include", "approved");
  await page.selectOption("#include", "campaign");
  await page.selectOption("#exclude", "internal");
  await page.selectOption("#media", "image");
  await waitFor("result-title", "Results (27)");
  assert.equal(await page.locator(".card").count(), 12);
  await page.click("#next");
  await waitFor("page-info", "Page 2 of 3");
  const csv = await download();
  assert.equal(csv.match(/sample-\d+\.jpg/g).length, 27);
  await page.click("#next");
  await waitFor("page-info", "Page 3 of 3");
  assert.equal(await page.locator(".card").count(), 3);
  assert.equal(await page.isDisabled("#next"), true);
  await page.click("#prev");
  await waitFor("page-info", "Page 2 of 3");
  await page.selectOption("#sort", "oldest");
  await waitFor("page-info", "Page 1 of 3");
  assert.equal(await page.locator(".card .title").first().innerText(), "Harbor 02");

  await page.setViewportSize({ width: 375, height: 800 });
  assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth), true);
  await page.selectOption("#exclude", "approved");
  await waitFor("result-title", "Results (0)");
  assert.equal((await download()).trim(), "uuid,title,description,filename,media_type,tags,created_at");
  await page.getByRole("button", { name: "Remove Exclude: approved" }).click();
  await waitFor("result-title", "Results (27)");
  await page.getByText("Clear all", { exact: true }).click();
  await waitFor("result-title", "Library (34)");
  await page.setViewportSize({ width: 1420, height: 940 });

  // 让前一次搜索挂起，等后一次搜索返回后再释放。
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  await page.route("**/api/assets?q=slow*", async route => {
    await pending;
    await route.fulfill({ status: 500 });
  });
  const slow = page.waitForRequest(r => r.url().includes("?q=slow"));
  await page.fill("#search", "slow");
  await slow;
  const cancelled = page.waitForEvent("requestfailed", r => r.url().includes("?q=slow"));
  await page.fill("#search", "Forest");
  await waitFor("result-title", "Results (1)");
  release();
  await cancelled;
  assert.equal(await page.locator(".card .title").innerText(), "Forest 33");

  await page.route("**/api/assets?*", r => r.fulfill({ status: 500 }), { times: 1 });
  await page.fill("#search", "harbor");
  await page.waitForSelector("#load-error:visible");
  await page.click("#retry");
  await waitFor("result-title", "Results (33)");
  await page.route("**/api/assets/export.csv?*", r => r.fulfill({ status: 500 }), { times: 1 });
  await page.click("#export-csv");
  await page.waitForSelector("#toast.err:visible");
  await page.getByText("Clear all", { exact: true }).click();
  await waitFor("result-title", "Library (34)");
  await page.fill("#search", "harbor");
  await page.selectOption("#media", "document");
  await page.selectOption("#include", "campaign");
  await page.selectOption("#exclude", "internal");
  await waitFor("result-title", "Results (1)");
  await page.click('.nav-item[data-view="collections"]');
  const collectionCount = await page.locator(".collection-card .muted").first().textContent();
  await page.click(".collection-card");
  await waitFor("result-title", "Results (32)");
  assert.equal(collectionCount, "33 assets");
  assert.equal(await page.inputValue("#search"), "harbor");
  assert.equal(await page.inputValue("#sort"), "oldest");
  assert.equal(await page.inputValue("#media"), "");
  assert.equal(await page.locator("#active-filters .chip").count(), 2);
  await page.selectOption("#media", "document");
  await waitFor("result-title", "Results (1)");
  await page.click(".card");
  await page.waitForSelector("#tag-add");
  await page.route("**/api/assets/*/file", r => r.fulfill({ status: 500 }), { times: 1 });
  await page.click("#d-download");
  await page.locator("#toast.err").filter({ hasText: "File download failed" }).waitFor();
  const [original, response] = await Promise.all([
    page.waitForEvent("download"),
    page.waitForResponse(r => r.url().endsWith("/file")),
    page.click("#d-download"),
  ]);
  assert.equal(response.status(), 200);
  assert.equal(original.suggestedFilename(), "sample-34.txt");
  assert.deepEqual(await readFile(await original.path()), Buffer.from("Harbor 34"));
  const anonymous = await page.request.get(response.url());
  assert.equal(anonymous.status(), 401);

  // 带路径含义的标签可以移除，素材仍留在集合和导出结果中。
  await page.fill("#tag-add", ".");
  await page.press("#tag-add", "Enter");
  const dotTag = page.locator("#tag-row .tag").filter({ hasText: /^\.\u00d7$/ });
  await dotTag.locator(".rm").click();
  await dotTag.waitFor({ state: "detached" });
  await page.waitForSelector("#tag-add");
  assert.equal(await dotTag.count(), 0);
  await page.click("#drawer-close");
  await waitFor("result-title", "Results (1)");
  assert.match(await download(), /sample-34\.txt/);

  const manifest = Buffer.from('{\n  "sample": "harbor"\n}\n');
  await page.click("#btn-upload");
  await page.uncheck("#ai-toggle");
  await page.setInputFiles("#file-input", {
    name: "reviewmanifest.json", mimeType: "application/json", buffer: manifest,
  });
  await page.waitForSelector("#upload-list .ok");
  await page.click("#upload-cancel");
  await page.getByText("Clear all", { exact: true }).click();
  await page.fill("#search", "reviewmanifest");
  await waitFor("result-title", "Results (1)");
  await page.click(".card");
  const [manifestFile, manifestResponse] = await Promise.all([
    page.waitForEvent("download"),
    page.waitForResponse(r => r.url().endsWith("/file")),
    page.click("#d-download"),
  ]);
  assert.equal(manifestResponse.status(), 200);
  assert.match(manifestResponse.headers()["content-type"], /^application\/json\b/);
  assert.equal(manifestFile.suggestedFilename(), "reviewmanifest.json");
  assert.deepEqual(await readFile(await manifestFile.path()), manifest);

  assert.deepEqual(errors, []);
}

(async () => {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const page = await browser.newPage({ viewport: { width: 1420, height: 940 } });
    page.setDefaultTimeout(10000);
    await checkLibrary(page);
    console.log("Library 浏览器测试通过");
  } finally {
    await browser.close();
  }
})();
