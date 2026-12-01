// Сквозная проверка панели на тестовой базе: вход, показатели, поиск с фильтром, карточка записи, «Готово» и «Вернуть».
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const out = await mkdtemp(join(tmpdir(), "brain-app-test-"));
const server = spawn(process.env.PYTHON || "/usr/bin/python3", [join(root, "tests/app_fixture.py"), out],
  { cwd: root, stdio: ["ignore", "pipe", "inherit"] });
const firstLine = await new Promise((ok, fail) => {
  createInterface({ input: server.stdout }).once("line", ok);
  server.once("exit", (code) => fail(new Error(`сервер завершился с кодом ${code}`)));
});
const { url } = JSON.parse(firstLine);
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "chrome", headless: true });
const failures = [];

try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  // Шрифты с Google Fonts не нужны: проверка не должна ходить в сеть.
  await ctx.route(/^https:\/\/fonts\./, (route) => route.fulfill({ contentType: "text/css", body: "" }));
  const page = await ctx.newPage();
  page.on("pageerror", (error) => failures.push(error.stack));
  page.on("console", (message) => { if (message.type() === "error") failures.push(message.text()); });

  await page.goto(url);
  await page.locator("#stats").waitFor({ timeout: 5000 });
  assert.equal(new URL(page.url()).search, "", "токен убран из адреса после входа");
  assert.match(await page.locator("#stats").innerText(), /1\s+задача просрочена/);
  assert.match(await page.locator("#att-list").innerText(), /Выложить пост/);

  // Поиск: запись находится по названию, фильтр «Задачи» показывает задачу из карточки.
  await page.locator("#q").fill("субтитры");
  await page.locator("#res [data-id]").first().waitFor();
  assert.match(await page.locator("#res").innerText(), /Субтитры для рилса/);
  await page.locator('[data-f="type"][data-v="todo"]').click();
  await page.locator("#res .ty", { hasText: "задача" }).waitFor();
  assert.match(await page.locator("#res").innerText(), /Проверить шрифт на телефоне/);

  // Карточка записи открывается по Enter и закрывается по Esc.
  await page.locator("#q").press("Enter");
  await page.locator(".rp h2", { hasText: "Субтитры для рилса" }).waitFor();
  assert.match(page.url(), /#record\/\d+$/);
  await page.keyboard.press("Escape");
  await page.locator(".rp").waitFor({ state: "detached" });

  // «Готово» убирает задачу, «Вернуть» возвращает.
  await page.locator("#att-list [data-done]").first().click();
  await page.locator(".toast", { hasText: "Задача закрыта" }).waitFor();
  assert.doesNotMatch(await page.locator("#att-list").innerText(), /Выложить пост/);
  await page.locator(".toast button").click();
  await page.locator("#att-list", { hasText: "Выложить пост" }).waitFor();

  // Телефон: без горизонтальной прокрутки.
  await page.setViewportSize({ width: 375, height: 812 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);

  assert.deepEqual(failures, []);
  console.log("ok");
} finally {
  await browser.close();
  server.kill();
  await rm(out, { recursive: true, force: true });
}
